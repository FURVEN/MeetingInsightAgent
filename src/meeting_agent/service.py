"""UI-independent service boundary for the Meeting Insight Agent."""

from __future__ import annotations

import logging
from collections.abc import Callable
from uuid import uuid4

from openai import OpenAI

from meeting_agent.agents.runtime import AgentRunner, OpenAIAgentRunner
from meeting_agent.config import Settings
from meeting_agent.errors import ConfigurationError, MeetingAgentError, openai_failure_reason
from meeting_agent.integrations.notion import publish_report
from meeting_agent.agents.material_reviewer import openai_screen_reader
from meeting_agent.schemas import (
    InputMode,
    MaterialFinding,
    MaterialReviewResult,
    WorkflowState,
    PipelineResult,
    PipelineStatus,
    ReportTemplate,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
)
from meeting_agent.tools.materials import load_materials
from meeting_agent.workflows import MeetingWorkflow
from meeting_agent.workflows.material_review import findings_to_answers, review_materials


logger = logging.getLogger(__name__)


def _resolve_agent_runner(
    settings: Settings,
    api_key: str | None,
    agent_runner: AgentRunner | None,
) -> AgentRunner:
    """Create the production Agents SDK runner only when one was not injected."""

    if agent_runner is not None:
        return agent_runner
    return OpenAIAgentRunner(
        settings.resolve_openai_api_key(api_key),
        timeout_seconds=settings.openai_timeout_seconds,
    )


def _resolve_audio_runtimes(
    settings: Settings,
    api_key: str | None,
    agent_runner: AgentRunner | None,
    transcription_client: object | None,
) -> tuple[AgentRunner, object]:
    """Create the Agent runner and STT client needed by an audio request."""

    if agent_runner is not None and transcription_client is not None:
        return agent_runner, transcription_client
    resolved_key = settings.resolve_openai_api_key(api_key)
    resolved_runner = agent_runner or OpenAIAgentRunner(
        resolved_key,
        timeout_seconds=settings.openai_timeout_seconds,
    )
    resolved_transcription_client = transcription_client or OpenAI(
        api_key=resolved_key,
        timeout=settings.openai_timeout_seconds,
    )
    return resolved_runner, resolved_transcription_client


def _attach_agent_metrics(state: WorkflowState, runner: AgentRunner) -> None:
    """Copy optional production-runner metrics into the serializable workflow result."""

    metrics = getattr(runner, "metrics", None)
    if not isinstance(metrics, list):
        return
    existing = list(state.get("agent_metrics", []))
    state["agent_metrics"] = [*existing, *metrics]


def _result_from_state(request_id: str, state: WorkflowState) -> PipelineResult:
    return PipelineResult(
        request_id=request_id,
        status=state.get("status", PipelineStatus.FAILED),
        report_template=state.get("report_template", ReportTemplate.MEETING),
        input_mode=state.get("input_mode", InputMode.AUDIO),
        classification=state.get("classification"),
        transcript=state.get("transcript"),
        task_name_hints=state.get("task_name_hints", []),
        glossary=state.get("glossary", {}),
        task_reviews=state.get("task_reviews", {}),
        deferred_fields=state.get("deferred_fields", []),
        report=state.get("report"),
        evidence=state.get("evidence", []),
        citations=state.get("citations", []),
        answer_sources=state.get("answer_sources", {}),
        rpa_task_batch=state.get("rpa_task_batch"),
        report_markdown=state.get("report_markdown"),
        notion_page_url=state.get("notion_page_url"),
        rpa_review=state.get("rpa_review"),
        clarification_round=state.get("clarification_round", 0),
        publish_to_notion_requested=state.get("publish_to_notion", False),
        notion_publish_blocked=state.get("notion_publish_blocked", False),
        notion_publish_overridden=state.get("notion_publish_overridden", False),
        agent_metrics=state.get("agent_metrics", []),
        warnings=state.get("warnings", []),
        errors=state.get("errors", []),
    )


def normalize_task_names(names: list[str] | None) -> list[str]:
    return list(dict.fromkeys(name.strip() for name in names or [] if name.strip()))


def run_meeting_agent(
    audio_path: str,
    original_filename: str,
    publish_to_notion: bool = False,
    *,
    progress_callback: Callable[[str], None] | None = None,
    api_key: str | None = None,
    chat_model: str | None = None,
    transcribe_model: str | None = None,
    task_name_hints: list[str] | None = None,
    report_template: ReportTemplate | str = ReportTemplate.MEETING,
    glossary: dict[str, str] | None = None,
    settings: Settings | None = None,
    openai_client: object | None = None,
    agent_runner: AgentRunner | None = None,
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
        hints = normalize_task_names(task_name_hints) if selected_report_template == ReportTemplate.RPA_BUSINESS_ANALYSIS else []
        if len(hints) > app_settings.max_rpa_tasks:
            raise ConfigurationError(f"과제명은 최대 {app_settings.max_rpa_tasks}개까지 입력할 수 있습니다.")
        selected_chat_model = app_settings.resolve_chat_model(chat_model)
        selected_transcribe_model = app_settings.resolve_transcribe_model(
            transcribe_model
        )
        agent_runner, openai_client = _resolve_audio_runtimes(
            app_settings,
            api_key,
            agent_runner,
            openai_client,
        )
        workflow = MeetingWorkflow(
            app_settings,
            agent_runner,
            openai_client,
            chat_model=selected_chat_model,
            transcribe_model=selected_transcribe_model,
            progress_callback=progress_callback,
            notion_client=notion_client,
        )
        initial_state: WorkflowState = {
            "request_id": request_id,
            "audio_path": audio_path,
            "original_filename": original_filename,
            "input_mode": InputMode.AUDIO,
            "publish_to_notion": publish_to_notion,
            "report_template": selected_report_template,
            "task_name_hints": hints,
            "glossary": dict(glossary or {}),
            "retry_count": 0,
            "clarification_round": 0,
            "notion_publish_blocked": False,
            "notion_publish_overridden": False,
            "agent_metrics": [],
            "warnings": [],
            "errors": [],
            "status": PipelineStatus.RUNNING,
            "current_step": "started",
        }
        final_state = workflow.run(initial_state)
        _attach_agent_metrics(final_state, agent_runner)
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
    publish_to_notion: bool = False,
    *,
    progress_callback: Callable[[str], None] | None = None,
    api_key: str | None = None,
    chat_model: str | None = None,
    task_name_hints: list[str] | None = None,
    report_template: ReportTemplate | str = ReportTemplate.MEETING,
    glossary: dict[str, str] | None = None,
    settings: Settings | None = None,
    agent_runner: AgentRunner | None = None,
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
        hints = normalize_task_names(task_name_hints) if selected_report_template == ReportTemplate.RPA_BUSINESS_ANALYSIS else []
        if len(hints) > app_settings.max_rpa_tasks:
            raise ConfigurationError(f"과제명은 최대 {app_settings.max_rpa_tasks}개까지 입력할 수 있습니다.")
        selected_chat_model = app_settings.resolve_chat_model(chat_model)
        agent_runner = _resolve_agent_runner(
            app_settings,
            api_key,
            agent_runner,
        )
        workflow = MeetingWorkflow(
            app_settings,
            agent_runner,
            None,
            chat_model=selected_chat_model,
            transcribe_model=app_settings.openai_transcribe_model,
            progress_callback=progress_callback,
            notion_client=notion_client,
        )
        initial_state: WorkflowState = {
            "request_id": request_id,
            "input_mode": InputMode.TRANSCRIPT,
            "transcript": transcript.strip(),
            "publish_to_notion": publish_to_notion,
            "report_template": selected_report_template,
            "task_name_hints": hints,
            "glossary": dict(glossary or {}),
            "retry_count": 0,
            "clarification_round": 0,
            "notion_publish_blocked": False,
            "notion_publish_overridden": False,
            "agent_metrics": [],
            "warnings": [],
            "errors": [],
            "status": PipelineStatus.RUNNING,
            "current_step": "started",
        }
        final_state = workflow.run(initial_state)
        _attach_agent_metrics(final_state, agent_runner)
        return _result_from_state(request_id, final_state)
    except MeetingAgentError as exc:
        logger.warning(
            "request_id=%s known_transcript_error=%s", request_id, type(exc).__name__
        )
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
    assignments: dict[str, str] | None = None,
    deferred_fields: list[str] | None = None,
    from_materials: bool = False,
    progress_callback: Callable[[str], None] | None = None,
    api_key: str | None = None,
    chat_model: str | None = None,
    settings: Settings | None = None,
    agent_runner: AgentRunner | None = None,
    notion_client: object | None = None,
) -> PipelineResult:
    """Resume an RPA analysis from a human clarification checkpoint."""

    request_id = previous_result.request_id
    app_settings = settings or Settings()
    try:
        if previous_result.status != PipelineStatus.NEEDS_INPUT and not assignments and not from_materials:
            raise ConfigurationError(
                "추가 답변을 기다리는 RPA 분석만 이어서 실행할 수 있습니다."
            )
        if previous_result.report_template != ReportTemplate.RPA_BUSINESS_ANALYSIS:
            raise ConfigurationError(
                "RPA 업무분석 결과에만 추가 답변을 반영할 수 있습니다."
            )
        if not isinstance(
            previous_result.report,
            (RpaBusinessAnalysisReport, RpaBusinessAnalysisBatch),
        ):
            raise ConfigurationError("이어갈 RPA 업무분석 초안이 없습니다.")
        if not previous_result.transcript or not previous_result.classification:
            raise ConfigurationError("이어갈 분석의 전사문 또는 분류 결과가 없습니다.")

        selected_chat_model = app_settings.resolve_chat_model(chat_model)
        agent_runner = _resolve_agent_runner(
            app_settings,
            api_key,
            agent_runner,
        )

        batch = previous_result.rpa_task_batch
        report = previous_result.report
        deferred = set(previous_result.deferred_fields) | set(deferred_fields or [])
        confirmed = {}
        for field, raw_answer in answers.items():
            answer = raw_answer.strip()
            if not answer:
                continue
            if answer.rstrip(".!?").strip() in {"모름", "모르겠습니다", "미정", "알 수 없음", "확인 필요", "현업 확인 필요"}:
                deferred.add(field)
            else:
                confirmed[field] = answer
                deferred.discard(field)
        answers = confirmed
        changed = {field.partition(".")[0] for field in answers}
        if assignments:
            if not batch or not isinstance(report, RpaBusinessAnalysisBatch):
                raise ConfigurationError("분류할 과제 목록이 없습니다.")
            ids = {s.task_id for s in batch.tasks}
            if any(q not in batch.ambiguous_excerpts or target not in ids for q, target in assignments.items()):
                raise ConfigurationError("원문 구간과 대상 과제를 다시 확인해 주세요.")
            segments = []
            for segment in batch.tasks:
                added = [q for q, target in assignments.items() if target == segment.task_id]
                if added:
                    excerpts = list(dict.fromkeys([*(segment.source_excerpts or [segment.source_text]), *added]))
                    excerpts.sort(key=lambda q: previous_result.transcript.find(q))
                    segment = segment.model_copy(update={"source_excerpts": excerpts, "source_text": "\n".join(excerpts)})
                    changed.add(segment.task_id)
                segments.append(segment)
            batch = batch.model_copy(update={"tasks": segments, "ambiguous_excerpts": [q for q in batch.ambiguous_excerpts if q not in assignments]})
            report = report.model_copy(update={"task_segments": segments})
        next_round = previous_result.clarification_round + (1 if (answers or proceed_with_unknowns) and not from_materials else 0)
        if proceed_with_unknowns:
            next_round = app_settings.max_clarification_rounds
        # Material answers do not use up a clarification round and are labelled by origin.
        used = sum(".material" in key for key in previous_result.answer_sources)
        suffix = f"material{used + 1}" if from_materials else f"round{next_round}"

        workflow = MeetingWorkflow(
            app_settings,
            agent_runner,
            None,
            chat_model=selected_chat_model,
            transcribe_model=app_settings.openai_transcribe_model,
            progress_callback=progress_callback,
            notion_client=notion_client,
        )
        continuation_state: WorkflowState = {
            "request_id": request_id,
            "input_mode": previous_result.input_mode,
            "publish_to_notion": previous_result.publish_to_notion_requested and not previous_result.notion_page_url,
            "report_template": ReportTemplate.RPA_BUSINESS_ANALYSIS,
            "transcript": previous_result.transcript,
            "classification": previous_result.classification,
            "report": report,
            "task_reviews": previous_result.task_reviews.copy(),
            "task_name_hints": previous_result.task_name_hints,
            "glossary": previous_result.glossary,
            "changed_tasks": sorted(changed),
            "deferred_fields": sorted(deferred),
            "rpa_review": previous_result.rpa_review,
            "rpa_task_batch": batch,
            "clarification_answers": answers,
            "citations": previous_result.citations,
            "answer_sources": {
                **previous_result.answer_sources,
                **{f"{key}.{suffix}": value for key, value in answers.items() if value.strip()},
            },
            "clarification_round": next_round,
            "resume_rpa_review": True,
            "notion_publish_blocked": False,
            "notion_publish_overridden": previous_result.notion_publish_overridden,
            "agent_metrics": list(previous_result.agent_metrics),
            "retry_count": 0,
            "warnings": list(previous_result.warnings),
            "errors": [],
            "status": PipelineStatus.RUNNING,
            "current_step": "rpa_resume_started",
        }
        final_state = workflow.run(continuation_state)
        _attach_agent_metrics(final_state, agent_runner)
        return _result_from_state(request_id, final_state).model_copy(
            update={"interview_sources": previous_result.interview_sources, "accepted_changes": previous_result.accepted_changes}
        )
    except MeetingAgentError as exc:
        logger.warning(
            "request_id=%s known_resume_error=%s", request_id, type(exc).__name__
        )
        return previous_result.model_copy(
            update={"status": PipelineStatus.FAILED, "errors": [str(exc)]}
        )
    except Exception:
        logger.exception("request_id=%s unexpected_resume_error", request_id)
        return previous_result.model_copy(
            update={
                "status": PipelineStatus.FAILED,
                "errors": [
                    f"추가 답변 반영 중 오류가 발생했습니다. 요청 ID: {request_id}"
                ],
            }
        )


def force_publish_to_notion(
    previous_result: PipelineResult,
    *,
    settings: Settings,
    notion_client: object | None = None,
) -> PipelineResult:
    """Publish a blocked RPA report after an explicit user override."""

    try:
        if not previous_result.notion_publish_blocked:
            raise ConfigurationError(
                "자동 게시가 차단된 결과만 수동으로 게시할 수 있습니다."
            )
        if previous_result.notion_page_url:
            raise ConfigurationError("이미 Notion에 게시된 결과입니다.")
        if previous_result.report is None or not previous_result.report_markdown:
            raise ConfigurationError("수동 게시할 보고서가 없습니다.")
        if not settings.notion_available:
            raise ConfigurationError(
                "Notion 토큰과 부모 페이지 URL을 먼저 입력해 주세요."
            )

        url = publish_report(
            previous_result.export_markdown,
            settings,
            client=notion_client,
        )
        warnings = list(previous_result.warnings)
        override_warning = "사용자가 미확인 필수 항목 경고를 확인하고 Notion 게시 차단을 수동으로 해제했습니다."
        if override_warning not in warnings:
            warnings.append(override_warning)
        return previous_result.model_copy(
            update={
                "status": PipelineStatus.COMPLETED_WITH_WARNING,
                "notion_page_url": url,
                "notion_publish_overridden": True,
                "warnings": warnings,
                "errors": [],
            }
        )
    except MeetingAgentError as exc:
        logger.warning(
            "request_id=%s manual_notion_publish_error=%s",
            previous_result.request_id,
            type(exc).__name__,
        )
        return previous_result.model_copy(update={"errors": [str(exc)]})
    except Exception:
        logger.exception(
            "request_id=%s unexpected_manual_notion_publish_error",
            previous_result.request_id,
        )
        return previous_result.model_copy(
            update={
                "errors": [
                    "Notion 수동 게시 중 예상하지 못한 오류가 발생했습니다. "
                    f"요청 ID: {previous_result.request_id}"
                ]
            }
        )


def review_materials_for(
    previous_result: PipelineResult,
    files: list[tuple[str, bytes]],
    *,
    progress_callback: Callable[[str], None] | None = None,
    api_key: str | None = None,
    chat_model: str | None = None,
    settings: Settings | None = None,
    agent_runner: AgentRunner | None = None,
    vision_client: object | None = None,
) -> MaterialReviewResult:
    """Let the material reviewer read business files and propose checklist updates.

    Proposals are returned for the analyst to approve; nothing is applied here.
    """

    app_settings = settings or Settings()
    request_id = previous_result.request_id
    try:
        materials = load_materials(files)
        model = app_settings.resolve_chat_model(chat_model)
        runner, client = _resolve_audio_runtimes(app_settings, api_key, agent_runner, vision_client)
        vision_metrics: list = []
        read_screen = openai_screen_reader(client, app_settings.resolve_vision_model(model), vision_metrics)
        findings, notes, rejected = review_materials(
            previous_result, materials, runner, read_screen, model, progress_callback
        )
        metrics = [*getattr(runner, "metrics", []), *vision_metrics]
        return MaterialReviewResult(findings=findings, notes=notes, rejected=rejected,
                                    agent_metrics=metrics if isinstance(metrics, list) else [])
    except MeetingAgentError as exc:
        logger.warning("request_id=%s material_review_error=%s", request_id, type(exc).__name__)
        return MaterialReviewResult(errors=[str(exc)])
    except Exception as exc:
        logger.warning("request_id=%s unexpected_material_review_error=%s", request_id, type(exc).__name__)
        reason = openai_failure_reason(exc, chat_model or app_settings.openai_chat_model)
        return MaterialReviewResult(errors=[f"{reason or '자료 검토 중 오류가 발생했습니다.'} 요청 ID: {request_id}"])


def apply_material_findings(
    previous_result: PipelineResult,
    findings: list[MaterialFinding],
    **kwargs,
) -> PipelineResult:
    """Apply approved findings through the same enrich-and-review path as analyst answers."""

    if not findings:
        return previous_result.model_copy(update={"errors": ["반영할 자료 확인 내용을 선택하세요."]})
    return continue_rpa_analysis(previous_result, findings_to_answers(findings), from_materials=True, **kwargs)
