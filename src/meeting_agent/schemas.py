"""Domain models and explicit workflow state definitions."""

from __future__ import annotations

from enum import Enum
from typing import Generic, TypeVar, Literal, TypeAlias, TypedDict

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from meeting_agent.dev_checklist import DEV_CHECKLIST_KEYS, ChecklistStatus


class MeetingType(str, Enum):
    PROJECT = "project"
    DECISION = "decision"
    STATUS = "status"
    BRAINSTORMING = "brainstorming"
    INTERVIEW = "interview"
    OTHER = "other"


class PipelineStatus(str, Enum):
    RUNNING = "running"
    NEEDS_INPUT = "needs_input"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNING = "completed_with_warning"
    FAILED = "failed"


class ReportTemplate(str, Enum):
    MEETING = "meeting"
    RPA_BUSINESS_ANALYSIS = "rpa_business_analysis"


class InputMode(str, Enum):
    AUDIO = "audio"
    TRANSCRIPT = "transcript"


class QuestionPriority(str, Enum):
    BLOCKING = "blocking"
    IMPORTANT = "important"
    OPTIONAL = "optional"


class RpaReviewAction(str, Enum):
    APPROVE = "approve"
    REVISE = "revise"
    ASK_USER = "ask_user"


class MeetingClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meeting_type: MeetingType
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("분류 근거는 비어 있을 수 없습니다.")
        return value


ActionItemStatus = Literal["예정", "진행 중", "완료", "보류"]


def normalize_action_status(value: object) -> ActionItemStatus:
    """Map free-form statuses (진행 예정, 완료 예정, 담당자 미정 ...) onto the four used in reports.

    Earlier work files hold such free-form values, so this runs before type validation.
    """

    text = "".join(str(value or "").split())
    if "예정" in text or not text:
        return "예정"
    if "진행" in text:
        return "진행 중"
    if "완료" in text:
        return "완료"
    if "보류" in text or "중단" in text:
        return "보류"
    return "예정"


class ActionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: str = Field(min_length=1)
    owner: str = "미정"
    due_date: str = "미정"
    status: ActionItemStatus = "예정"

    @field_validator("task")
    @classmethod
    def validate_task(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("할 일은 비어 있을 수 없습니다.")
        return value

    @field_validator("owner", "due_date", mode="before")
    @classmethod
    def normalize_unknown(cls, value: object) -> str:
        if value is None or not str(value).strip():
            return "미정"
        return str(value).strip()

    @field_validator("status", mode="before")
    @classmethod
    def normalize_status(cls, value: object) -> str:
        return normalize_action_status(value)


class MeetingReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    meeting_type: MeetingType
    one_line_summary: str = Field(min_length=1)
    overview: str = Field(min_length=1)
    agendas: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)

    @field_validator("title", "one_line_summary", "overview")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("필수 텍스트는 비어 있을 수 없습니다.")
        return value


class RpaProcessStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: int = Field(ge=1)
    actor: str = "미정"
    action: str = Field(min_length=1)
    system: str = "미정"
    input_data: str = "미정"
    output_data: str = "미정"

    @field_validator("action")
    @classmethod
    def validate_action(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("프로세스 단계의 업무 내용은 비어 있을 수 없습니다.")
        return value

    @field_validator("actor", "system", "input_data", "output_data", mode="before")
    @classmethod
    def normalize_step_unknown(cls, value: object) -> str:
        if value is None or not str(value).strip():
            return "미정"
        return str(value).strip()


DevChecklistKey: TypeAlias = Literal[DEV_CHECKLIST_KEYS]  # type: ignore[valid-type]


class DevChecklistItem(BaseModel):
    """One development-readiness item; see meeting_agent.dev_checklist for the full list."""

    model_config = ConfigDict(extra="forbid")

    key: DevChecklistKey
    status: ChecklistStatus
    detail: str = Field(description="원문에서 확인된 내용. 없으면 빈 문자열")
    missing: str = Field(description="개발 전에 더 확인해야 할 부분. 없으면 빈 문자열")

    @field_validator("detail", "missing", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> str:
        return "" if value is None else str(value).strip()


class TranscriptInterpretation(BaseModel):
    """How a garbled or colloquial passage was read, so an analyst can verify it."""

    model_config = ConfigDict(extra="forbid")

    original: str = Field(description="원문 구절을 오타·띄어쓰기까지 그대로 복사")
    interpreted: str = Field(description="문맥으로 해석한 의미")
    kind: Literal["용어", "지시·생략", "문장"] = Field(
        description="용어: 오인식·약어 용어 복원, 지시·생략: 그거·거기 등 대상 연결, 문장: 끊긴 문장 이어 읽기"
    )
    basis: str = Field(description="해석 근거가 된 앞뒤 문맥")
    confidence: Literal["높음", "낮음"]

    @field_validator("original", "interpreted", "basis", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> str:
        return "" if value is None else str(value).strip()


class RpaBusinessAnalysisReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    department: str = "미정"
    process_name: str = Field(min_length=1)
    process_owner: str = "미정"
    purpose: str = Field(min_length=1)
    trigger: str = "미정"
    frequency: str = "미정"
    monthly_volume: str = "미정"
    average_handling_time: str = "미정"
    systems: list[str] = Field(default_factory=list)
    input_data: list[str] = Field(default_factory=list)
    output_data: list[str] = Field(default_factory=list)
    current_process_summary: str = Field(min_length=1)
    process_steps: list[RpaProcessStep] = Field(default_factory=list)
    business_rules: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)
    pain_points: list[str] = Field(default_factory=list)
    automation_scope: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    automation_feasibility: Literal["높음", "중간", "낮음", "검토 필요"] = "검토 필요"
    expected_benefits: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    security_considerations: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    # Defaults to empty so work files saved before the checklist existed still load.
    dev_checklist: list[DevChecklistItem] = Field(default_factory=list)
    interpretations: list[TranscriptInterpretation] = Field(default_factory=list)

    @field_validator("title", "process_name", "purpose", "current_process_summary")
    @classmethod
    def validate_rpa_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("RPA 업무분석 필수 텍스트는 비어 있을 수 없습니다.")
        return value

    @field_validator(
        "department",
        "process_owner",
        "trigger",
        "frequency",
        "monthly_volume",
        "average_handling_time",
        mode="before",
    )
    @classmethod
    def normalize_rpa_unknown(cls, value: object) -> str:
        if value is None or not str(value).strip():
            return "미정"
        return str(value).strip()


class RpaTaskSegment(BaseModel):
    """One explicitly described RPA task segmented from a batch interview."""

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1)
    order: int = Field(ge=1)
    task_name: str = Field(min_length=1)
    source_text: str = Field(min_length=1)
    matched_hint: str | None = None
    source_excerpts: list[str] = Field(default_factory=list)
    segmentation_reason: str = Field(min_length=1)

    @field_validator("task_id", "task_name", "source_text", "segmentation_reason")
    @classmethod
    def strip_task_segment_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("RPA 과제 구간의 필수 텍스트는 비어 있을 수 없습니다.")
        return value


class RpaTaskBatch(BaseModel):
    """Ordered task boundaries discovered in one recording or transcript."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    shared_context: list[str] = Field(default_factory=list)
    ambiguous_excerpts: list[str] = Field(default_factory=list)
    tasks: list[RpaTaskSegment]

    @field_validator("title")
    @classmethod
    def strip_batch_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("다과제 분석 제목은 비어 있을 수 없습니다.")
        return value

    @model_validator(mode="after")
    def validate_unique_tasks(self) -> "RpaTaskBatch":
        task_ids = [task.task_id for task in self.tasks]
        orders = [task.order for task in self.tasks]
        if len(task_ids) != len(set(task_ids)):
            raise ValueError("RPA 과제 ID가 중복되었습니다.")
        if len(orders) != len(set(orders)):
            raise ValueError("RPA 과제 순서가 중복되었습니다.")
        return self


class RpaBusinessAnalysisBatch(BaseModel):
    """One independently analyzable RPA report per discovered task."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    shared_context: list[str] = Field(default_factory=list)
    task_segments: list[RpaTaskSegment] = Field(min_length=1)
    reports: list[RpaBusinessAnalysisReport] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_task_report_alignment(self) -> "RpaBusinessAnalysisBatch":
        if len(self.task_segments) != len(self.reports):
            raise ValueError("분리된 RPA 과제 수와 분석서 수가 일치해야 합니다.")
        return self


class ClarificationQuestion(BaseModel):
    """A focused question whose answer can improve an RPA analysis."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1)
    task_id: str | None = None
    question: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    priority: QuestionPriority
    example_answer: str | None = None

    @field_validator("field", "question", "reason")
    @classmethod
    def strip_question_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("추가 확인 질문의 필수 텍스트는 비어 있을 수 없습니다.")
        return value

    @field_validator("example_answer", mode="before")
    @classmethod
    def normalize_example(cls, value: object) -> str | None:
        if value is None or not str(value).strip():
            return None
        return str(value).strip()

    @field_validator("task_id", mode="before")
    @classmethod
    def normalize_task_id(cls, value: object) -> str | None:
        if value is None or not str(value).strip():
            return None
        return str(value).strip()


class MaterialRequest(BaseModel):
    description: str
    reason: str


class SourceConflict(BaseModel):
    question: str
    quotes: list[str] = Field(min_length=2)


class RpaReviewDecision(BaseModel):
    """Structured output from the RPA completeness reviewer."""

    model_config = ConfigDict(extra="forbid")

    material_requests: list[MaterialRequest] = Field(default_factory=list)
    conflicts: list[SourceConflict] = Field(default_factory=list)
    action: RpaReviewAction
    completeness_score: int = Field(ge=0, le=100)
    questions: list[ClarificationQuestion] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=1)

    @field_validator("contradictions")
    @classmethod
    def clean_contradictions(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value.strip()]

    @field_validator("summary")
    @classmethod
    def strip_review_summary(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("RPA 검토 요약은 비어 있을 수 없습니다.")
        return value


class MaterialFinding(BaseModel):
    """One checklist gap the material review agent could fill from a business-provided file."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    checklist_key: DevChecklistKey
    status: Literal["확인됨", "일부 확인"]
    detail: str = Field(description="자료에서 확인한 개발 정보")
    missing: str = Field(description="자료로도 남는 확인 사항. 없으면 빈 문자열")
    source_file: str
    location: str = Field(description="시트·열 또는 화면 영역")
    observed: list[str] = Field(description="도구 결과에 그대로 나온 열 이름·화면 글자")


class MaterialReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[MaterialFinding]
    notes: list[str] = Field(description="자료로 확인하지 못한 점, 기존 내용과의 충돌")


class MaterialReviewResult(BaseModel):
    """What the material reviewer proposes; nothing is applied until the analyst approves."""

    findings: list[MaterialFinding] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    rejected: int = 0
    agent_metrics: list[AgentCallMetric] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


GeneratedReport: TypeAlias = (
    MeetingReport | RpaBusinessAnalysisReport | RpaBusinessAnalysisBatch
)


class AgentCallMetric(BaseModel):
    """Cost and latency evidence captured for one specialist-agent call."""

    agent_name: str
    model: str
    duration_ms: int = Field(ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class Citation(BaseModel):
    """One field of a final report and its verbatim source excerpt."""

    task_id: str
    field: str
    claim: str
    source: str
    quote: str


ReportT = TypeVar("ReportT", bound=BaseModel)


class CitedReport(BaseModel, Generic[ReportT]):
    report: ReportT
    citations: list[Citation]


class EvidenceItem(BaseModel):
    group: str
    label: str
    claim: str
    citation: Citation | None = None


class WorkflowState(TypedDict, total=False):
    request_id: str
    audio_path: str
    original_filename: str
    input_mode: InputMode
    publish_to_notion: bool
    report_template: ReportTemplate
    transcript: str
    transcript_valid: bool
    transcript_warnings: list[str]
    classification: MeetingClassification
    task_name_hints: list[str]
    glossary: dict[str, str]
    task_reviews: dict[str, RpaReviewDecision]
    deferred_fields: list[str]
    changed_tasks: list[str]
    report: GeneratedReport
    citations: list[Citation]
    evidence: list[EvidenceItem]
    evidence_errors: list[str]
    answer_sources: dict[str, str]
    rpa_task_batch: RpaTaskBatch
    report_markdown: str
    validation_errors: list[str]
    retry_count: int
    rpa_review: RpaReviewDecision
    clarification_answers: dict[str, str]
    clarification_round: int
    resume_rpa_review: bool
    notion_publish_blocked: bool
    notion_publish_overridden: bool
    agent_metrics: list[AgentCallMetric]
    notion_page_url: str | None
    current_step: str
    warnings: list[str]
    errors: list[str]
    status: PipelineStatus


class InterviewSource(BaseModel):
    label: str
    start: int
    end: int


class InterviewChange(BaseModel):
    task: str
    kind: Literal["추가", "변경", "충돌", "답변 발견"]
    previous_quote: str
    summary: str
    source_number: int = Field(ge=1)
    quote: str
    question_field: str


class AcceptedChange(BaseModel):
    change: InterviewChange
    source_label: str


class PipelineResult(BaseModel):
    accepted_changes: list[AcceptedChange] = Field(default_factory=list)
    imported_draft: bool = False

    @property
    def export_markdown(self) -> str:
        base = self.report_markdown or ""
        if not self.accepted_changes:
            return base
        lines = [base, "## 후속 인터뷰 반영 사항"]
        for item in self.accepted_changes:
            change = item.change
            lines.append(f"- **{change.task} · {change.kind}** {change.summary} ({item.source_label})")
        return "\n\n".join(lines)

    interview_sources: list[InterviewSource] = Field(default_factory=list)

    def transcript_source_label(self, quote: str) -> str:
        from meeting_agent.text_match import locate

        text = self.transcript or ""
        matches = [s.label for s in self.interview_sources if locate(quote, text[s.start:s.end])]
        return " / ".join(matches) or "전사문"

    request_id: str
    status: PipelineStatus
    report_template: ReportTemplate = ReportTemplate.MEETING
    input_mode: InputMode = InputMode.AUDIO
    classification: MeetingClassification | None = None
    transcript: str | None = None
    task_name_hints: list[str] = Field(default_factory=list)
    # Spoken or misrecognized form -> standard term, confirmed by the analyst after a first pass.
    glossary: dict[str, str] = Field(default_factory=dict)
    task_reviews: dict[str, RpaReviewDecision] = Field(default_factory=dict)
    deferred_fields: list[str] = Field(default_factory=list)
    report: GeneratedReport | None = None
    citations: list[Citation] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    answer_sources: dict[str, str] = Field(default_factory=dict)
    rpa_task_batch: RpaTaskBatch | None = None
    report_markdown: str | None = None
    notion_page_url: str | None = None
    rpa_review: RpaReviewDecision | None = None
    clarification_round: int = 0
    publish_to_notion_requested: bool = False
    notion_publish_blocked: bool = False
    notion_publish_overridden: bool = False
    agent_metrics: list[AgentCallMetric] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
