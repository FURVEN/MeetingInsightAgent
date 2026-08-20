"""LangGraph orchestration for the meeting analysis pipeline."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langgraph.graph import END, START, StateGraph

from meeting_agent.config import Settings
from meeting_agent.errors import PublishError
from meeting_agent.integrations.notion import publish_report
from meeting_agent.nodes.classification import classify_meeting
from meeting_agent.nodes.input_validation import validate_input
from meeting_agent.nodes.report_generation import (
    generate_report,
    revise_report,
    segment_rpa_tasks,
)
from meeting_agent.nodes.report_validation import validate_report
from meeting_agent.nodes.rpa_review import (
    accept_rpa_review_warnings,
    enrich_rpa_report,
    pause_for_clarification,
    prepare_rpa_revision,
    review_rpa_completeness,
)
from meeting_agent.nodes.transcript_validation import validate_transcript
from meeting_agent.nodes.transcription import transcribe_audio
from meeting_agent.renderer import render_report_markdown
from meeting_agent.schemas import (
    InputMode,
    MeetingAgentState,
    PipelineStatus,
    ReportTemplate,
    RpaReviewAction,
)


ProgressCallback = Callable[[str], None]


def route_after_transcript(state: MeetingAgentState) -> str:
    return "valid" if state.get("transcript_valid", False) else "invalid"


def route_after_classification(state: MeetingAgentState) -> str:
    if state.get("report_template") == ReportTemplate.RPA_BUSINESS_ANALYSIS:
        return "rpa_batch"
    return "meeting"


def route_after_report_validation(state: MeetingAgentState, max_retries: int) -> str:
    if not state.get("validation_errors"):
        if state.get("report_template") == ReportTemplate.RPA_BUSINESS_ANALYSIS:
            return "review"
        return "valid"
    if state.get("retry_count", 0) < max_retries:
        return "revise"
    return "warning"


def route_from_start(state: MeetingAgentState) -> str:
    if state.get("resume_rpa_review", False):
        return "resume_rpa"
    if state.get("input_mode") == InputMode.TRANSCRIPT:
        return "provided_transcript"
    return "new_analysis"


def route_after_rpa_review(
    state: MeetingAgentState,
    max_report_retries: int,
    max_clarification_rounds: int,
) -> str:
    review = state["rpa_review"]
    if review.action == RpaReviewAction.APPROVE:
        return "approve"
    if review.action == RpaReviewAction.ASK_USER:
        if state.get("clarification_round", 0) < max_clarification_rounds:
            return "ask_user"
        return "warning"
    if state.get("retry_count", 0) < max_report_retries:
        return "revise"
    return "warning"


def build_graph(
    settings: Settings,
    openai_client: Any,
    *,
    chat_model: str | None = None,
    transcribe_model: str | None = None,
    progress_callback: ProgressCallback | None = None,
    notion_client: Any | None = None,
):
    """Build and compile the bounded meeting-analysis state graph."""

    selected_chat_model = chat_model or settings.openai_chat_model
    selected_transcribe_model = transcribe_model or settings.openai_transcribe_model

    def notify(result: dict) -> dict:
        step = result.get("current_step")
        if step and progress_callback:
            progress_callback(str(step))
        return result

    def input_node(state: MeetingAgentState) -> dict:
        return notify(validate_input(state))

    def transcription_node(state: MeetingAgentState) -> dict:
        return notify(transcribe_audio(state, openai_client, selected_transcribe_model))

    def transcript_validation_node(state: MeetingAgentState) -> dict:
        result = validate_transcript(state, settings.min_transcript_length)
        existing_warnings = state.get("warnings", [])
        transcript_warnings = result.get("transcript_warnings", [])
        result["warnings"] = [*existing_warnings, *transcript_warnings]
        if not result["transcript_valid"]:
            result.update(
                {
                    "status": PipelineStatus.FAILED,
                    "errors": ["전사문이 너무 짧거나 비어 있어 회의 분석을 진행할 수 없습니다."],
                }
            )
        return notify(result)

    def classification_node(state: MeetingAgentState) -> dict:
        return notify(classify_meeting(state, openai_client, selected_chat_model))

    def generation_node(state: MeetingAgentState) -> dict:
        return notify(generate_report(state, openai_client, selected_chat_model))

    def rpa_segmentation_node(state: MeetingAgentState) -> dict:
        return notify(
            segment_rpa_tasks(
                state,
                openai_client,
                selected_chat_model,
                settings.max_rpa_tasks,
            )
        )

    def validation_node(state: MeetingAgentState) -> dict:
        return notify(validate_report(state))

    def rpa_review_node(state: MeetingAgentState) -> dict:
        return notify(
            review_rpa_completeness(state, openai_client, selected_chat_model)
        )

    def rpa_enrichment_node(state: MeetingAgentState) -> dict:
        return notify(enrich_rpa_report(state, openai_client, selected_chat_model))

    def prepare_rpa_revision_node(state: MeetingAgentState) -> dict:
        return notify(prepare_rpa_revision(state))

    def clarification_node(state: MeetingAgentState) -> dict:
        return notify(pause_for_clarification(state))

    def accept_rpa_warning_node(state: MeetingAgentState) -> dict:
        return notify(accept_rpa_review_warnings(state))

    def revision_node(state: MeetingAgentState) -> dict:
        return notify(revise_report(state, openai_client, selected_chat_model))

    def render_node(state: MeetingAgentState) -> dict:
        return notify(
            {
                "report_markdown": render_report_markdown(state["report"]),
                "current_step": "report_rendered",
            }
        )

    def finish_with_warning_node(state: MeetingAgentState) -> dict:
        warnings = [
            *state.get("warnings", []),
            "자동 수정 후에도 일부 검증 항목이 남았습니다. 게시 전 내용을 확인해 주세요.",
        ]
        return notify(
            {
                "report_markdown": render_report_markdown(state["report"]),
                "warnings": warnings,
                "status": PipelineStatus.COMPLETED_WITH_WARNING,
                "current_step": "completed_with_warning",
            }
        )

    def publish_node(state: MeetingAgentState) -> dict:
        warnings = list(state.get("warnings", []))
        if not state.get("publish_to_notion", False):
            status = PipelineStatus.COMPLETED_WITH_WARNING if warnings else PipelineStatus.COMPLETED
            return notify({"status": status, "current_step": "completed"})

        if state.get("notion_publish_blocked", False):
            if not any("Notion 자동 게시를 차단" in warning for warning in warnings):
                warnings.append("필수 확인사항이 남아 있어 Notion 자동 게시를 차단했습니다.")
            return notify(
                {
                    "warnings": warnings,
                    "status": PipelineStatus.COMPLETED_WITH_WARNING,
                    "current_step": "completed_with_warning",
                }
            )

        if not settings.notion_available:
            warnings.append("Notion 설정이 없어 게시를 건너뛰었습니다.")
            return notify(
                {
                    "warnings": warnings,
                    "status": PipelineStatus.COMPLETED_WITH_WARNING,
                    "current_step": "completed_with_warning",
                }
            )

        try:
            url = publish_report(
                state["report"],
                state["report_markdown"],
                settings,
                client=notion_client,
            )
        except PublishError as exc:
            warnings.append(str(exc))
            return notify(
                {
                    "warnings": warnings,
                    "status": PipelineStatus.COMPLETED_WITH_WARNING,
                    "current_step": "completed_with_warning",
                }
            )

        return notify(
            {
                "notion_page_url": url,
                "status": PipelineStatus.COMPLETED,
                "current_step": "published",
            }
        )

    workflow = StateGraph(MeetingAgentState)
    workflow.add_node("validate_input", input_node)
    workflow.add_node("transcribe_audio", transcription_node)
    workflow.add_node("validate_transcript", transcript_validation_node)
    workflow.add_node("classify_meeting", classification_node)
    workflow.add_node("generate_report", generation_node)
    workflow.add_node("segment_rpa_tasks", rpa_segmentation_node)
    workflow.add_node("validate_report", validation_node)
    workflow.add_node("review_rpa_completeness", rpa_review_node)
    workflow.add_node("enrich_rpa_report", rpa_enrichment_node)
    workflow.add_node("prepare_rpa_revision", prepare_rpa_revision_node)
    workflow.add_node("await_user_input", clarification_node)
    workflow.add_node("accept_rpa_review_warnings", accept_rpa_warning_node)
    workflow.add_node("revise_report", revision_node)
    workflow.add_node("render_report", render_node)
    workflow.add_node("publish_or_finish", publish_node)
    workflow.add_node("finish_with_warning", finish_with_warning_node)

    workflow.add_conditional_edges(
        START,
        route_from_start,
        {
            "new_analysis": "validate_input",
            "provided_transcript": "validate_transcript",
            "resume_rpa": "enrich_rpa_report",
        },
    )
    workflow.add_edge("validate_input", "transcribe_audio")
    workflow.add_edge("transcribe_audio", "validate_transcript")
    workflow.add_conditional_edges(
        "validate_transcript",
        route_after_transcript,
        {"valid": "classify_meeting", "invalid": END},
    )
    workflow.add_conditional_edges(
        "classify_meeting",
        route_after_classification,
        {"meeting": "generate_report", "rpa_batch": "segment_rpa_tasks"},
    )
    workflow.add_edge("segment_rpa_tasks", "generate_report")
    workflow.add_edge("generate_report", "validate_report")
    workflow.add_conditional_edges(
        "validate_report",
        lambda state: route_after_report_validation(state, settings.max_report_retries),
        {
            "valid": "render_report",
            "review": "review_rpa_completeness",
            "revise": "revise_report",
            "warning": "finish_with_warning",
        },
    )
    workflow.add_conditional_edges(
        "review_rpa_completeness",
        lambda state: route_after_rpa_review(
            state,
            settings.max_report_retries,
            settings.max_clarification_rounds,
        ),
        {
            "approve": "render_report",
            "ask_user": "await_user_input",
            "revise": "prepare_rpa_revision",
            "warning": "accept_rpa_review_warnings",
        },
    )
    workflow.add_edge("enrich_rpa_report", "validate_report")
    workflow.add_edge("prepare_rpa_revision", "revise_report")
    workflow.add_edge("await_user_input", END)
    workflow.add_edge("accept_rpa_review_warnings", "render_report")
    workflow.add_edge("revise_report", "validate_report")
    workflow.add_edge("render_report", "publish_or_finish")
    workflow.add_edge("publish_or_finish", END)
    workflow.add_edge("finish_with_warning", END)

    return workflow.compile()
