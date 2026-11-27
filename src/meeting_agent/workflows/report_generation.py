"""Workflow steps backed by explicit report specialist agents."""

from __future__ import annotations

import logging

from agents.exceptions import ModelBehaviorError
from openai import APIConnectionError, APIStatusError, APITimeoutError
from pydantic import ValidationError


from meeting_agent.agents import (
    create_meeting_writer_agent,
    create_report_reviser_agent,
    create_rpa_analyst_agent,
    create_rpa_segmenter_agent,
)
from meeting_agent.agents.runtime import AgentRunner
from meeting_agent.errors import ReportGenerationError
from meeting_agent.prompts import (
    report_input,
    rpa_task_analysis_input,
    rpa_task_segmentation_input,
    revision_input,
)
from meeting_agent.schemas import (
    WorkflowState,
    CitedReport,
    MeetingReport,
    ReportTemplate,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
    RpaTaskBatch,
)


def _report_model(
    state: WorkflowState,
) -> (
    type[MeetingReport]
    | type[RpaBusinessAnalysisReport]
    | type[RpaBusinessAnalysisBatch]
):
    if isinstance(state.get("report"), RpaBusinessAnalysisBatch):
        return RpaBusinessAnalysisBatch
    if state.get("report_template") == ReportTemplate.RPA_BUSINESS_ANALYSIS:
        return RpaBusinessAnalysisReport
    return MeetingReport


def _parse_report(
    runner: AgentRunner,
    model: str,
    user_prompt: str,
    report_model: type[MeetingReport] | type[RpaBusinessAnalysisReport],
) -> CitedReport:
    if report_model is MeetingReport:
        agent = create_meeting_writer_agent(model)
    else:
        agent = create_rpa_analyst_agent(model)
    try:
        return runner.run(agent, user_prompt, CitedReport[report_model])
    except (ValidationError, ModelBehaviorError):
        return runner.run(agent, user_prompt + "\n보고서와 인용 항목의 필수 필드 및 자료형을 확인하세요.", CitedReport[report_model])


def segment_rpa_tasks(
    state: WorkflowState,
    runner: AgentRunner,
    model: str,
    max_tasks: int,
) -> dict:
    try:
        task_batch = runner.run(
            create_rpa_segmenter_agent(model),
            rpa_task_segmentation_input(state["transcript"], max_tasks, state.get("task_name_hints")),
            RpaTaskBatch,
        )
        transcript = state["transcript"]
        hints = state.get("task_name_hints", [])
        ambiguous = list(dict.fromkeys(q for q in task_batch.ambiguous_excerpts if q.strip() and q in transcript))
        groups = {}
        for task in sorted(task_batch.tasks, key=lambda item: item.order):
            hint = next((name for name in hints if name in (task.matched_hint, task.task_name)), None)
            name = hint or task.task_name
            excerpts = task.source_excerpts or [task.source_text]
            verified = []
            for quote in excerpts:
                if not quote.strip() or quote not in transcript:
                    continue
                parts = [quote]
                for unclear in ambiguous:
                    parts = [piece for part in parts for piece in part.split(unclear)]
                verified.extend(piece.strip() for piece in parts if piece.strip() and not any(piece.strip() in q for q in ambiguous))
            if verified:
                if name not in groups:
                    groups[name] = (task, hint, [])
                groups[name][2].extend(verified)

        total_tasks = len(groups)
        normalized_tasks = []
        for name, (task, hint, excerpts) in list(groups.items())[:max_tasks]:
            verified = sorted(set(excerpts), key=transcript.index)
            index = len(normalized_tasks) + 1
            normalized_tasks.append(task.model_copy(update={
                "task_id": f"T{index:02d}", "order": index, "matched_hint": hint,
                "task_name": name, "source_text": "\n".join(verified),
                "source_excerpts": verified if task.source_excerpts or hints or len(verified) > 1 else [],
            }))
        task_batch = task_batch.model_copy(update={"tasks": normalized_tasks, "ambiguous_excerpts": ambiguous})
    except Exception as exc:
        raise ReportGenerationError(
            f"RPA 과제 구간을 분리하지 못했습니다. 한 번에 최대 {max_tasks}개 과제를 지원합니다."
        ) from exc
    result: dict = {
        "rpa_task_batch": task_batch,
        "current_step": "rpa_tasks_segmented",
    }
    if total_tasks > max_tasks:
        result["warnings"] = [
            *state.get("warnings", []),
            f"감지된 RPA 과제 {total_tasks}개 중 현재 지원 한도인 앞선 {max_tasks}개만 분석합니다.",
        ]
    return result


def generate_report(state: WorkflowState, runner: AgentRunner, model: str) -> dict:
    report_model = _report_model(state)
    is_rpa = report_model is RpaBusinessAnalysisReport
    try:
        if is_rpa:
            task_batch = state.get("rpa_task_batch")
            if task_batch is None:
                raise ValueError("RPA 과제 분리 결과가 없습니다.")
            outputs = [
                _parse_report(
                    runner,
                    model,
                    rpa_task_analysis_input(segment, task_batch.shared_context),
                    RpaBusinessAnalysisReport,
                )
                for segment in task_batch.tasks
            ]
            report = RpaBusinessAnalysisBatch(
                title=task_batch.title,
                shared_context=task_batch.shared_context,
                task_segments=task_batch.tasks,
                reports=[output.report for output in outputs],
            )
            citations = [
                citation
                for task, output in zip(task_batch.tasks, outputs, strict=True)
                for citation in output.citations
                if citation.task_id == task.task_id
            ]
        else:
            output = _parse_report(
                runner,
                model,
                report_input(state["transcript"], state["classification"]),
                report_model,
            )
            report, citations = output.report, output.citations
    except Exception as exc:
        status = exc.status_code if isinstance(exc, APIStatusError) else None
        logging.getLogger(__name__).warning(
            "report_generation_failed request_id=%s model=%s exception=%s status=%s",
            state.get("request_id"), model, type(exc).__name__, status,
        )
        if isinstance(exc, APITimeoutError):
            reason = "모델 응답 시간이 초과되었습니다. 잠시 후 다시 시도하세요."
        elif isinstance(exc, APIConnectionError):
            reason = "OpenAI에 연결하지 못했습니다. 연결 상태를 확인한 뒤 다시 시도하세요."
        elif isinstance(exc, APIStatusError) and exc.code == "context_length_exceeded":
            reason = "모델의 입력 한도를 초과했습니다. 인터뷰 자료를 나누어 분석하세요."
        elif isinstance(exc, APIStatusError) and exc.code == "insufficient_quota":
            reason = "사용 가능한 API 할당량이 부족합니다. 프로젝트 결제 및 사용 한도를 확인하세요."
        elif status:
            reason = {
                400: "OpenAI가 문서 생성 요청 형식을 거부했습니다. 관리자에게 문의하세요.",
                401: "OpenAI API 키 인증에 실패했습니다. 입력한 키를 확인하세요.",
                403: f"{model} 호출 권한이 없습니다. 프로젝트의 모델 접근 권한을 확인하세요.",
                404: f"{model}을 사용할 수 없습니다. 다른 분석 모델을 선택하세요.",
                429: "호출 한도에 도달했습니다. 잠시 후 다시 시도하세요.",
            }.get(status, "OpenAI 요청이 실패했습니다. 잠시 후 다시 시도하세요.") + f" (HTTP {status})"
        elif isinstance(exc, (ModelBehaviorError, ValidationError)):
            reason = "두 번의 생성 시도에서 보고서 형식을 검증하지 못했습니다."
        else:
            reason = "문서 생성 중 내부 오류가 발생했습니다. 관리자에게 문의하세요."
        raise ReportGenerationError(f"{reason} 요청 ID: {state.get('request_id', '미상')}") from exc
    return {"report": report, "citations": citations, "current_step": "report_generated"}


def revise_report(state: WorkflowState, runner: AgentRunner, model: str) -> dict:
    report_model = _report_model(state)
    current = state["report"]
    if isinstance(current, RpaBusinessAnalysisBatch):
        reports = list(current.reports)
        citations = list(state.get("citations", []))
        for index, segment in enumerate(current.task_segments):
            if state.get("resume_rpa_review") and segment.task_id not in state.get("changed_tasks", []):
                continue
            errors = state.get("validation_errors", [])
            relevant = [error for error in errors if segment.task_id in error]
            if not relevant and any(task.task_id in error for task in current.task_segments for error in errors):
                continue
            local: WorkflowState = {
                **state, "report": reports[index], "transcript": segment.source_text,
                "validation_errors": [f"과제 ID: {segment.task_id}", *(relevant or errors)],
                "answer_sources": {k: v for k, v in state.get("answer_sources", {}).items()
                                   if k.startswith(segment.task_id + ".")},
            }
            fixed = revise_report(local, runner, model)
            reports[index] = fixed["report"]
            citations = [c for c in citations if c.task_id != segment.task_id]
            citations.extend(c for c in fixed["citations"] if c.task_id == segment.task_id)
        return {"report": current.model_copy(update={"reports": reports}), "citations": citations,
                "retry_count": state.get("retry_count", 0) + 1, "current_step": "report_revised"}
    try:
        agent = create_report_reviser_agent(model, report_model)
        output = runner.run(
            agent,
            revision_input(
                state["transcript"],
                state["classification"],
                state["report"],
                state.get("validation_errors", []),
                state.get("answer_sources", {}),
            ),
            CitedReport[report_model],
        )
    except Exception as exc:
        raise ReportGenerationError("회의록 자동 수정에 실패했습니다.") from exc

    return {
        "report": output.report,
        "citations": output.citations,
        "retry_count": state.get("retry_count", 0) + 1,
        "current_step": "report_revised",
    }
