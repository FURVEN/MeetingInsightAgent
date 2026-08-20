"""Meeting report generation and bounded revision."""

from __future__ import annotations

from typing import Any

from meeting_agent.config import response_reasoning_options
from meeting_agent.errors import ReportGenerationError
from meeting_agent.prompts import (
    RPA_ANALYSIS_SYSTEM_PROMPT,
    REPORT_SYSTEM_PROMPT,
    REVISION_SYSTEM_PROMPT,
    RPA_TASK_SEGMENTATION_SYSTEM_PROMPT,
    report_input,
    rpa_analysis_input,
    rpa_task_analysis_input,
    rpa_task_segmentation_input,
    revision_input,
)
from meeting_agent.schemas import (
    GeneratedReport,
    MeetingAgentState,
    MeetingReport,
    ReportTemplate,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
    RpaTaskBatch,
)


def _report_model(
    state: MeetingAgentState,
) -> type[MeetingReport] | type[RpaBusinessAnalysisReport] | type[RpaBusinessAnalysisBatch]:
    if isinstance(state.get("report"), RpaBusinessAnalysisBatch):
        return RpaBusinessAnalysisBatch
    if state.get("report_template") == ReportTemplate.RPA_BUSINESS_ANALYSIS:
        return RpaBusinessAnalysisReport
    return MeetingReport


def _parse_report(
    client: Any,
    model: str,
    system_prompt: str,
    user_prompt: str,
    report_model: (
        type[MeetingReport]
        | type[RpaBusinessAnalysisReport]
        | type[RpaBusinessAnalysisBatch]
    ),
) -> GeneratedReport:
    response = client.responses.parse(
        model=model,
        **response_reasoning_options(model),
        input=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        text_format=report_model,
    )
    parsed = getattr(response, "output_parsed", None)
    if parsed is None:
        raise ValueError("구조화된 회의록 결과가 없습니다.")
    if isinstance(parsed, report_model):
        return parsed
    return report_model.model_validate(parsed)


def segment_rpa_tasks(
    state: MeetingAgentState,
    client: Any,
    model: str,
    max_tasks: int,
) -> dict:
    try:
        response = client.responses.parse(
            model=model,
            **response_reasoning_options(model),
            input=[
                {"role": "system", "content": RPA_TASK_SEGMENTATION_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": rpa_task_segmentation_input(state["transcript"]),
                },
            ],
            text_format=RpaTaskBatch,
        )
        parsed = getattr(response, "output_parsed", None)
        task_batch = (
            parsed if isinstance(parsed, RpaTaskBatch) else RpaTaskBatch.model_validate(parsed)
        )
        if len(task_batch.tasks) > max_tasks:
            raise ValueError(f"과제 수가 최대 {max_tasks}개를 초과했습니다.")
        normalized_tasks = [
            task.model_copy(update={"task_id": f"T{index:02d}", "order": index})
            for index, task in enumerate(
                sorted(task_batch.tasks, key=lambda item: item.order), start=1
            )
        ]
        task_batch = task_batch.model_copy(update={"tasks": normalized_tasks})
    except Exception as exc:
        raise ReportGenerationError(
            f"RPA 과제 구간을 분리하지 못했습니다. 한 번에 최대 {max_tasks}개 과제를 지원합니다."
        ) from exc
    return {"rpa_task_batch": task_batch, "current_step": "rpa_tasks_segmented"}


def generate_report(state: MeetingAgentState, client: Any, model: str) -> dict:
    report_model = _report_model(state)
    is_rpa = report_model is RpaBusinessAnalysisReport
    try:
        if is_rpa and state.get("rpa_task_batch"):
            task_batch = state["rpa_task_batch"]
            reports = [
                _parse_report(
                    client,
                    model,
                    RPA_ANALYSIS_SYSTEM_PROMPT,
                    rpa_task_analysis_input(segment, task_batch.shared_context),
                    RpaBusinessAnalysisReport,
                )
                for segment in task_batch.tasks
            ]
            report = RpaBusinessAnalysisBatch(
                title=task_batch.title,
                shared_context=task_batch.shared_context,
                task_segments=task_batch.tasks,
                reports=reports,
            )
        else:
            report = _parse_report(
                client,
                model,
                RPA_ANALYSIS_SYSTEM_PROMPT if is_rpa else REPORT_SYSTEM_PROMPT,
                (
                    rpa_analysis_input(state["transcript"], state["classification"])
                    if is_rpa
                    else report_input(state["transcript"], state["classification"])
                ),
                report_model,
            )
    except Exception as exc:
        raise ReportGenerationError(
            "회의록 생성에 실패했습니다. 모델 설정을 확인한 뒤 다시 시도해 주세요."
        ) from exc
    return {"report": report, "current_step": "report_generated"}


def revise_report(state: MeetingAgentState, client: Any, model: str) -> dict:
    report_model = _report_model(state)
    try:
        report = _parse_report(
            client,
            model,
            REVISION_SYSTEM_PROMPT,
            revision_input(
                state["transcript"],
                state["classification"],
                state["report"],
                state.get("validation_errors", []),
            ),
            report_model,
        )
    except Exception as exc:
        raise ReportGenerationError("회의록 자동 수정에 실패했습니다.") from exc

    return {
        "report": report,
        "retry_count": state.get("retry_count", 0) + 1,
        "current_step": "report_revised",
    }
