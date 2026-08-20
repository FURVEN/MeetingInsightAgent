"""Workflow steps backed by explicit report specialist agents."""

from __future__ import annotations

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
) -> MeetingReport | RpaBusinessAnalysisReport:
    if report_model is MeetingReport:
        agent = create_meeting_writer_agent(model)
    else:
        agent = create_rpa_analyst_agent(model)
    return runner.run(agent, user_prompt, report_model)


def segment_rpa_tasks(
    state: WorkflowState,
    runner: AgentRunner,
    model: str,
    max_tasks: int,
) -> dict:
    try:
        task_batch = runner.run(
            create_rpa_segmenter_agent(model),
            rpa_task_segmentation_input(state["transcript"], max_tasks),
            RpaTaskBatch,
        )
        ordered_tasks = sorted(task_batch.tasks, key=lambda item: item.order)
        total_tasks = len(ordered_tasks)
        selected_tasks = ordered_tasks[:max_tasks]
        normalized_tasks = [
            task.model_copy(update={"task_id": f"T{index:02d}", "order": index})
            for index, task in enumerate(selected_tasks, start=1)
        ]
        task_batch = task_batch.model_copy(update={"tasks": normalized_tasks})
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
            reports = [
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
                reports=reports,
            )
        else:
            report = _parse_report(
                runner,
                model,
                report_input(state["transcript"], state["classification"]),
                report_model,
            )
    except Exception as exc:
        raise ReportGenerationError(
            "분석 문서 생성에 실패했습니다. 모델 설정을 확인한 뒤 다시 시도해 주세요."
        ) from exc
    return {"report": report, "current_step": "report_generated"}


def revise_report(state: WorkflowState, runner: AgentRunner, model: str) -> dict:
    report_model = _report_model(state)
    try:
        agent = create_report_reviser_agent(model, report_model)
        report = runner.run(
            agent,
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
