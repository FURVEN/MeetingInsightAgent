"""Code-orchestrated meeting workflow with bounded validation and human review."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from meeting_agent.agents.runtime import AgentRunner
from meeting_agent.config import Settings
from meeting_agent.errors import PublishError, ReportGenerationError
from meeting_agent.integrations.notion import publish_report
from meeting_agent.tools.transcription import transcribe_audio
from meeting_agent.workflows.classification import classify_meeting
from meeting_agent.workflows.input_validation import validate_input
from meeting_agent.workflows.report_generation import (
    generate_report,
    revise_report,
    segment_rpa_tasks,
)
from meeting_agent.workflows.report_validation import validate_report
from meeting_agent.workflows.rpa_review import (
    accept_rpa_review_warnings,
    enrich_rpa_report,
    pause_for_clarification,
    prepare_rpa_revision,
    review_rpa_completeness,
)
from meeting_agent.workflows.transcript_validation import validate_transcript
from meeting_agent.renderer import render_report_markdown
from meeting_agent.schemas import (
    InputMode,
    WorkflowState,
    PipelineStatus,
    ReportTemplate,
    RpaReviewAction,
)


ProgressCallback = Callable[[str], None]

VALIDATION_WARNING = "자동 수정 후에도 일부 검증 항목이 남았습니다. 게시 전 내용을 확인해 주세요."


class MeetingWorkflow:
    """Explicit orchestration so agent roles, retries, and stop points stay visible."""

    def __init__(
        self,
        settings: Settings,
        agent_runner: AgentRunner,
        transcription_client: Any,
        *,
        chat_model: str,
        transcribe_model: str,
        progress_callback: ProgressCallback | None = None,
        notion_client: Any | None = None,
    ) -> None:
        self.settings = settings
        self.agent_runner = agent_runner
        self.transcription_client = transcription_client
        self.chat_model = chat_model
        self.transcribe_model = transcribe_model
        self.progress_callback = progress_callback
        self.notion_client = notion_client

    def _apply(self, state: WorkflowState, changes: dict) -> None:
        state.update(changes)
        step = changes.get("current_step")
        if step and self.progress_callback:
            self.progress_callback(str(step))

    def _validate_transcript(self, state: WorkflowState) -> bool:
        changes = validate_transcript(state, self.settings.min_transcript_length)
        changes["warnings"] = [
            *state.get("warnings", []),
            *changes.get("transcript_warnings", []),
        ]
        if not changes["transcript_valid"]:
            changes.update(
                status=PipelineStatus.FAILED,
                errors=[
                    "전사문이 너무 짧거나 비어 있어 회의 분석을 진행할 수 없습니다."
                ],
            )
        self._apply(state, changes)
        return bool(changes["transcript_valid"])

    def _render(self, state: WorkflowState) -> None:
        self._apply(
            state,
            {
                "report_markdown": render_report_markdown(state["report"]),
                "current_step": "report_rendered",
            },
        )

    def _finish_validation_warning(self, state: WorkflowState) -> None:
        self._apply(
            state,
            {
                "report_markdown": render_report_markdown(state["report"]),
                "warnings": [*state.get("warnings", []), VALIDATION_WARNING],
                "status": PipelineStatus.COMPLETED_WITH_WARNING,
                "current_step": "completed_with_warning",
            },
        )

    def _publish_or_finish(self, state: WorkflowState) -> None:
        warnings = list(state.get("warnings", []))
        if not state.get("publish_to_notion", False):
            status = (
                PipelineStatus.COMPLETED_WITH_WARNING
                if warnings
                else PipelineStatus.COMPLETED
            )
            self._apply(state, {"status": status, "current_step": "completed"})
            return

        if state.get("notion_publish_blocked", False):
            if not any("Notion 자동 게시를 차단" in item for item in warnings):
                warnings.append(
                    "필수 확인사항이 남아 있어 Notion 자동 게시를 차단했습니다."
                )
            self._apply(
                state,
                {
                    "warnings": warnings,
                    "status": PipelineStatus.COMPLETED_WITH_WARNING,
                    "current_step": "completed_with_warning",
                },
            )
            return

        if not self.settings.notion_available:
            warnings.append("Notion 설정이 없어 게시를 건너뛰었습니다.")
            self._apply(
                state,
                {
                    "warnings": warnings,
                    "status": PipelineStatus.COMPLETED_WITH_WARNING,
                    "current_step": "completed_with_warning",
                },
            )
            return

        try:
            url = publish_report(
                state["report_markdown"],
                self.settings,
                client=self.notion_client,
            )
        except PublishError as exc:
            warnings.append(str(exc))
            self._apply(
                state,
                {
                    "warnings": warnings,
                    "status": PipelineStatus.COMPLETED_WITH_WARNING,
                    "current_step": "completed_with_warning",
                },
            )
            return

        self._apply(
            state,
            {
                "notion_page_url": url,
                "status": PipelineStatus.COMPLETED,
                "current_step": "published",
            },
        )

    def _revise_or_keep_draft(self, state: WorkflowState) -> bool:
        """Revise once; an RPA draft is kept (False) when the revision call fails."""

        try:
            changes = revise_report(state, self.agent_runner, self.chat_model)
        except ReportGenerationError:
            if state.get("report_template") != ReportTemplate.RPA_BUSINESS_ANALYSIS:
                raise
            state["warnings"] = [*state.get("warnings", []), "자동 수정 호출을 완료하지 못해 기존 과제별 초안을 표시합니다."]
            return False
        self._apply(state, changes)
        return True

    def _keep_rpa_validation_warning(self, state: WorkflowState) -> None:
        """Carry on to the completeness review so the analyst still gets questions."""

        warnings = list(state.get("warnings", []))
        if VALIDATION_WARNING not in warnings:
            warnings.append(VALIDATION_WARNING)
        self._apply(state, {"warnings": warnings, "notion_publish_blocked": True})

    def _analyze_report(self, state: WorkflowState) -> WorkflowState:
        while True:
            self._apply(state, validate_report(state))
            if state.get("validation_errors"):
                limit = self.settings.max_report_retries
                if state.get("evidence_errors"):
                    limit = min(limit, 1)
                if state.get("retry_count", 0) < limit and self._revise_or_keep_draft(state):
                    continue
                if state.get("report_template") != ReportTemplate.RPA_BUSINESS_ANALYSIS:
                    self._finish_validation_warning(state)
                    return state
                self._keep_rpa_validation_warning(state)

            if state.get("report_template") != ReportTemplate.RPA_BUSINESS_ANALYSIS:
                self._render(state)
                self._publish_or_finish(state)
                return state

            self._apply(
                state,
                review_rpa_completeness(state, self.agent_runner, self.chat_model),
            )
            review = state["rpa_review"]
            if review.action == RpaReviewAction.APPROVE:
                self._render(state)
                self._publish_or_finish(state)
                return state
            if review.action == RpaReviewAction.ASK_USER:
                if (
                    state.get("clarification_round", 0)
                    < self.settings.max_clarification_rounds
                ):
                    self._apply(state, pause_for_clarification(state))
                    return state
                self._apply(
                    state,
                    accept_rpa_review_warnings(state, reason="clarification_limit"),
                )
                self._render(state)
                self._publish_or_finish(state)
                return state
            if state.get("retry_count", 0) < self.settings.max_report_retries:
                self._apply(state, prepare_rpa_revision(state))
                if self._revise_or_keep_draft(state):
                    continue
            self._apply(
                state,
                accept_rpa_review_warnings(state, reason="revision_limit"),
            )
            self._render(state)
            self._publish_or_finish(state)
            return state

    def run(self, initial_state: WorkflowState) -> WorkflowState:
        state = initial_state.copy()
        if state.get("resume_rpa_review", False):
            self._apply(
                state,
                enrich_rpa_report(state, self.agent_runner, self.chat_model),
            )
            return self._analyze_report(state)

        if state.get("input_mode") == InputMode.AUDIO:
            self._apply(state, validate_input(state))
            self._apply(
                state,
                transcribe_audio(
                    state,
                    self.transcription_client,
                    self.transcribe_model,
                ),
            )
        if not self._validate_transcript(state):
            return state

        self._apply(
            state,
            classify_meeting(state, self.agent_runner, self.chat_model),
        )
        if state.get("report_template") == ReportTemplate.RPA_BUSINESS_ANALYSIS:
            self._apply(
                state,
                segment_rpa_tasks(
                    state,
                    self.agent_runner,
                    self.chat_model,
                    self.settings.max_rpa_tasks,
                ),
            )
            if not state["rpa_task_batch"].tasks:
                self._apply(state, {
                    "warnings": [*state.get("warnings", []), "원문에서 분리할 과제를 확인하지 못했습니다."],
                    "status": PipelineStatus.COMPLETED_WITH_WARNING,
                })
                return state
        self._apply(
            state,
            generate_report(state, self.agent_runner, self.chat_model),
        )
        return self._analyze_report(state)
