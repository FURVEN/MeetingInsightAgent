"""UI-independent service boundary for the Meeting Insight Agent."""

from __future__ import annotations

import logging
from collections.abc import Callable
from uuid import uuid4

from openai import OpenAI

from meeting_agent.config import Settings
from meeting_agent.errors import ConfigurationError, MeetingAgentError
from meeting_agent.graph import build_graph
from meeting_agent.schemas import (
    InputMode,
    MeetingAgentState,
    PipelineResult,
    PipelineStatus,
    ReportTemplate,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
)


logger = logging.getLogger(__name__)


def _result_from_state(request_id: str, state: MeetingAgentState) -> PipelineResult:
    return PipelineResult(
        request_id=request_id,
        status=state.get("status", PipelineStatus.FAILED),
        report_template=state.get("report_template", ReportTemplate.MEETING),
        input_mode=state.get("input_mode", InputMode.AUDIO),
        classification=state.get("classification"),
        transcript=state.get("transcript"),
        report=state.get("report"),
        rpa_task_batch=state.get("rpa_task_batch"),
        report_markdown=state.get("report_markdown"),
        notion_page_url=state.get("notion_page_url"),
        rpa_review=state.get("rpa_review"),
        clarification_round=state.get("clarification_round", 0),
        publish_to_notion_requested=state.get("publish_to_notion", False),
        notion_publish_blocked=state.get("notion_publish_blocked", False),
        warnings=state.get("warnings", []),
        errors=state.get("errors", []),
    )


def run_meeting_agent(
    audio_path: str,
    original_filename: str,
    publish_to_notion: bool = False,
    *,
    progress_callback: Callable[[str], None] | None = None,
    api_key: str | None = None,
    chat_model: str | None = None,
    transcribe_model: str | None = None,
    report_template: ReportTemplate | str = ReportTemplate.MEETING,
    settings: Settings | None = None,
    openai_client: object | None = None,
    notion_client: object | None = None,
) -> PipelineResult:
    """Run the complete pipeline and return only safe domain output."""

    request_id = str(uuid4())
    app_settings = settings or Settings()
    selected_report_template = ReportTemplate.MEETING

    try:
        try:
            selected_report_template = ReportTemplate(report_template)
        except ValueError as exc:
            raise ConfigurationError("지원하지 않는 결과 양식입니다.") from exc
        selected_chat_model = app_settings.resolve_chat_model(chat_model)
        selected_transcribe_model = app_settings.resolve_transcribe_model(transcribe_model)
        if openai_client is None:
            resolved_api_key = app_settings.resolve_openai_api_key(api_key)
            openai_client = OpenAI(api_key=resolved_api_key)

        graph = build_graph(
            app_settings,
            openai_client,
            chat_model=selected_chat_model,
            transcribe_model=selected_transcribe_model,
            progress_callback=progress_callback,
            notion_client=notion_client,
        )
        initial_state: MeetingAgentState = {
            "request_id": request_id,
            "audio_path": audio_path,
            "original_filename": original_filename,
            "input_mode": InputMode.AUDIO,
            "publish_to_notion": publish_to_notion,
            "report_template": selected_report_template,
            "retry_count": 0,
            "clarification_round": 0,
            "notion_publish_blocked": False,
            "warnings": [],
            "errors": [],
            "status": PipelineStatus.RUNNING,
            "current_step": "started",
        }
        final_state = graph.invoke(initial_state)
        return _result_from_state(request_id, final_state)
    except MeetingAgentError as exc:
        logger.warning("request_id=%s known_error=%s", request_id, type(exc).__name__)
        return PipelineResult(
            request_id=request_id,
            status=PipelineStatus.FAILED,
            report_template=selected_report_template,
            errors=[str(exc)],
        )
    except Exception:
        logger.exception("request_id=%s unexpected_pipeline_error", request_id)
        return PipelineResult(
            request_id=request_id,
            status=PipelineStatus.FAILED,
            report_template=selected_report_template,
            errors=[f"예상하지 못한 오류가 발생했습니다. 요청 ID: {request_id}"],
        )


def run_transcript_agent(
    transcript: str,
    source_name: str = "직접 입력",
    publish_to_notion: bool = False,
    *,
    progress_callback: Callable[[str], None] | None = None,
    api_key: str | None = None,
    chat_model: str | None = None,
    report_template: ReportTemplate | str = ReportTemplate.MEETING,
    settings: Settings | None = None,
    openai_client: object | None = None,
    notion_client: object | None = None,
) -> PipelineResult:
    """Analyze an existing transcript without uploading or transcribing audio."""

    request_id = str(uuid4())
    app_settings = settings or Settings()
    selected_report_template = ReportTemplate.MEETING
    try:
        try:
            selected_report_template = ReportTemplate(report_template)
        except ValueError as exc:
            raise ConfigurationError("지원하지 않는 결과 양식입니다.") from exc
        selected_chat_model = app_settings.resolve_chat_model(chat_model)
        if openai_client is None:
            resolved_api_key = app_settings.resolve_openai_api_key(api_key)
            openai_client = OpenAI(api_key=resolved_api_key)

        graph = build_graph(
            app_settings,
            openai_client,
            chat_model=selected_chat_model,
            progress_callback=progress_callback,
            notion_client=notion_client,
        )
        initial_state: MeetingAgentState = {
            "request_id": request_id,
            "original_filename": source_name.strip() or "직접 입력",
            "input_mode": InputMode.TRANSCRIPT,
            "transcript": transcript.strip(),
            "publish_to_notion": publish_to_notion,
            "report_template": selected_report_template,
            "retry_count": 0,
            "clarification_round": 0,
            "notion_publish_blocked": False,
            "warnings": [],
            "errors": [],
            "status": PipelineStatus.RUNNING,
            "current_step": "started",
        }
        final_state = graph.invoke(initial_state)
        return _result_from_state(request_id, final_state)
    except MeetingAgentError as exc:
        logger.warning("request_id=%s known_transcript_error=%s", request_id, type(exc).__name__)
        return PipelineResult(
            request_id=request_id,
            status=PipelineStatus.FAILED,
            report_template=selected_report_template,
            input_mode=InputMode.TRANSCRIPT,
            errors=[str(exc)],
        )
    except Exception:
        logger.exception("request_id=%s unexpected_transcript_error", request_id)
        return PipelineResult(
            request_id=request_id,
            status=PipelineStatus.FAILED,
            report_template=selected_report_template,
            input_mode=InputMode.TRANSCRIPT,
            errors=[f"예상하지 못한 오류가 발생했습니다. 요청 ID: {request_id}"],
        )


def continue_rpa_analysis(
    previous_result: PipelineResult,
    answers: dict[str, str],
    *,
    proceed_with_unknowns: bool = False,
    progress_callback: Callable[[str], None] | None = None,
    api_key: str | None = None,
    chat_model: str | None = None,
    settings: Settings | None = None,
    openai_client: object | None = None,
    notion_client: object | None = None,
) -> PipelineResult:
    """Resume an RPA analysis from a human clarification checkpoint."""

    request_id = previous_result.request_id
    app_settings = settings or Settings()
    try:
        if previous_result.status != PipelineStatus.NEEDS_INPUT:
            raise ConfigurationError("추가 답변을 기다리는 RPA 분석만 이어서 실행할 수 있습니다.")
        if previous_result.report_template != ReportTemplate.RPA_BUSINESS_ANALYSIS:
            raise ConfigurationError("RPA 업무분석 결과에만 추가 답변을 반영할 수 있습니다.")
        if not isinstance(
            previous_result.report,
            (RpaBusinessAnalysisReport, RpaBusinessAnalysisBatch),
        ):
            raise ConfigurationError("이어갈 RPA 업무분석 초안이 없습니다.")
        if not previous_result.transcript or not previous_result.classification:
            raise ConfigurationError("이어갈 분석의 전사문 또는 분류 결과가 없습니다.")

        selected_chat_model = app_settings.resolve_chat_model(chat_model)
        if openai_client is None:
            resolved_api_key = app_settings.resolve_openai_api_key(api_key)
            openai_client = OpenAI(api_key=resolved_api_key)

        next_round = previous_result.clarification_round + 1
        if proceed_with_unknowns:
            next_round = app_settings.max_clarification_rounds

        graph = build_graph(
            app_settings,
            openai_client,
            chat_model=selected_chat_model,
            progress_callback=progress_callback,
            notion_client=notion_client,
        )
        continuation_state: MeetingAgentState = {
            "request_id": request_id,
            "original_filename": "",
            "input_mode": previous_result.input_mode,
            "publish_to_notion": previous_result.publish_to_notion_requested,
            "report_template": ReportTemplate.RPA_BUSINESS_ANALYSIS,
            "transcript": previous_result.transcript,
            "classification": previous_result.classification,
            "report": previous_result.report,
            "report_markdown": previous_result.report_markdown or "",
            "rpa_review": previous_result.rpa_review,
            "rpa_task_batch": previous_result.rpa_task_batch,
            "clarification_answers": answers,
            "clarification_round": next_round,
            "resume_rpa_review": True,
            "notion_publish_blocked": False,
            "retry_count": 0,
            "warnings": list(previous_result.warnings),
            "errors": [],
            "status": PipelineStatus.RUNNING,
            "current_step": "rpa_resume_started",
        }
        final_state = graph.invoke(continuation_state)
        return _result_from_state(request_id, final_state)
    except MeetingAgentError as exc:
        logger.warning("request_id=%s known_resume_error=%s", request_id, type(exc).__name__)
        return previous_result.model_copy(
            update={"status": PipelineStatus.FAILED, "errors": [str(exc)]}
        )
    except Exception:
        logger.exception("request_id=%s unexpected_resume_error", request_id)
        return previous_result.model_copy(
            update={
                "status": PipelineStatus.FAILED,
                "errors": [f"추가 답변 반영 중 오류가 발생했습니다. 요청 ID: {request_id}"],
            }
        )
