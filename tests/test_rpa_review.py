from __future__ import annotations

from meeting_agent.config import Settings
from meeting_agent.nodes.rpa_review import (
    MAX_QUESTIONS_PER_ROUND,
    detect_rpa_gaps,
    review_rpa_completeness,
)
from meeting_agent.schemas import (
    MeetingClassification,
    PipelineStatus,
    QuestionPriority,
    ReportTemplate,
    RpaBusinessAnalysisReport,
    RpaBusinessAnalysisBatch,
    RpaReviewDecision,
    RpaTaskBatch,
)
from meeting_agent.service import continue_rpa_analysis, run_meeting_agent

from conftest import FakeOpenAI


TRANSCRIPT = (
    "담당자가 매일 사내 시스템에서 자료를 내려받아 엑셀로 비교하고 결과를 공유합니다. "
    "일부 불일치 건은 사람이 직접 원인을 확인해야 하며 자동화 범위는 추가 협의가 필요합니다."
)


def _sparse_report() -> RpaBusinessAnalysisReport:
    return RpaBusinessAnalysisReport(
        title="자료 비교 업무 RPA 분석",
        process_name="자료 비교",
        purpose="두 자료의 일치 여부를 확인합니다.",
        current_process_summary="담당자가 자료를 받아 수작업으로 비교합니다.",
    )


class RecordingPages:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return {"url": "https://notion.example/page"}


class RecordingNotion:
    def __init__(self) -> None:
        self.pages = RecordingPages()


def test_deterministic_gap_detector_prioritizes_and_limits_questions() -> None:
    questions = detect_rpa_gaps(_sparse_report())

    assert len(questions) > MAX_QUESTIONS_PER_ROUND
    assert questions[0].priority == QuestionPriority.BLOCKING
    assert any(item.field == "process_steps" for item in questions)
    assert any(item.field == "automation_scope" for item in questions)


def test_reviewer_cannot_approve_when_critical_fields_are_missing(
    approved_rpa_review: RpaReviewDecision,
) -> None:
    client = FakeOpenAI("unused", [approved_rpa_review])
    result = review_rpa_completeness(
        {
            "report": _sparse_report(),
            "transcript": TRANSCRIPT,
            "warnings": [],
            "clarification_round": 0,
        },
        client,
        "test-model",
    )

    assert result["rpa_review"].action.value == "ask_user"
    assert len(result["rpa_review"].questions) == MAX_QUESTIONS_PER_ROUND
    assert result["rpa_review"].completeness_score < 95


def test_batch_reviewer_groups_questions_by_task(
    approved_rpa_review: RpaReviewDecision,
    rpa_task_batch: RpaTaskBatch,
) -> None:
    batch = RpaBusinessAnalysisBatch(
        title=rpa_task_batch.title,
        shared_context=rpa_task_batch.shared_context,
        task_segments=rpa_task_batch.tasks,
        reports=[_sparse_report()],
    )
    client = FakeOpenAI("unused", [approved_rpa_review])

    result = review_rpa_completeness(
        {
            "report": batch,
            "transcript": TRANSCRIPT,
            "warnings": [],
            "clarification_round": 0,
        },
        client,
        "test-model",
    )

    questions = result["rpa_review"].questions
    assert len(questions) == 3
    assert all(question.task_id == "T01" for question in questions)
    assert all(question.field.startswith("T01.") for question in questions)


def test_rpa_pipeline_pauses_and_does_not_publish_missing_analysis(
    tmp_path,
    classification: MeetingClassification,
    approved_rpa_review: RpaReviewDecision,
    rpa_task_batch: RpaTaskBatch,
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    notion = RecordingNotion()
    settings = Settings(
        enable_notion_publish=True,
        notion_token="secret",
        notion_database_id="database",
    )

    result = run_meeting_agent(
        str(audio),
        "meeting.wav",
        publish_to_notion=True,
        report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        settings=settings,
        openai_client=FakeOpenAI(
            TRANSCRIPT,
            [classification, rpa_task_batch, _sparse_report(), approved_rpa_review],
        ),
        notion_client=notion,
    )

    assert result.status == PipelineStatus.NEEDS_INPUT
    assert result.report_markdown
    assert result.notion_page_url is None
    assert result.notion_publish_blocked is True
    assert notion.pages.calls == []


def test_user_answers_enrich_report_and_resume_without_retranscription(
    tmp_path,
    classification: MeetingClassification,
    rpa_report: RpaBusinessAnalysisReport,
    approved_rpa_review: RpaReviewDecision,
    rpa_task_batch: RpaTaskBatch,
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    initial = run_meeting_agent(
        str(audio),
        "meeting.wav",
        report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        settings=Settings(),
        openai_client=FakeOpenAI(
            TRANSCRIPT,
            [classification, rpa_task_batch, _sparse_report(), approved_rpa_review],
        ),
    )
    resume_client = FakeOpenAI("must-not-be-used", [rpa_report, approved_rpa_review])

    result = continue_rpa_analysis(
        initial,
        {
            "T01.process_steps": "ERP 조회부터 결과 저장까지 4단계입니다.",
            "T01.automation_scope": "자료 다운로드부터 정상 건 결과 저장까지입니다.",
        },
        settings=Settings(),
        openai_client=resume_client,
    )

    assert result.status == PipelineStatus.COMPLETED
    assert result.clarification_round == 1
    assert isinstance(result.report, RpaBusinessAnalysisBatch)
    assert result.report.reports[0] == rpa_report
    assert resume_client.audio.transcriptions.calls == []
    assert len(resume_client.responses.calls) == 2


def test_blocking_gaps_after_limit_are_warning_and_block_notion(
    tmp_path,
    classification: MeetingClassification,
    approved_rpa_review: RpaReviewDecision,
    rpa_task_batch: RpaTaskBatch,
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    notion = RecordingNotion()
    settings = Settings(
        enable_notion_publish=True,
        notion_token="secret",
        notion_database_id="database",
        max_clarification_rounds=2,
    )
    initial = run_meeting_agent(
        str(audio),
        "meeting.wav",
        publish_to_notion=True,
        report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        settings=settings,
        openai_client=FakeOpenAI(
            TRANSCRIPT,
            [classification, rpa_task_batch, _sparse_report(), approved_rpa_review],
        ),
        notion_client=notion,
    )

    result = continue_rpa_analysis(
        initial,
        {},
        proceed_with_unknowns=True,
        settings=settings,
        openai_client=FakeOpenAI("unused", [approved_rpa_review]),
        notion_client=notion,
    )

    assert result.status == PipelineStatus.COMPLETED_WITH_WARNING
    assert result.clarification_round == 2
    assert result.notion_publish_blocked is True
    assert any("Notion 자동 게시를 차단" in item for item in result.warnings)
    assert notion.pages.calls == []
