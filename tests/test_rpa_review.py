from __future__ import annotations

from meeting_agent.config import Settings
from meeting_agent.workflows.rpa_review import (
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
from meeting_agent.service import (
    continue_rpa_analysis,
    force_publish_to_notion,
    run_meeting_agent,
)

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


def test_batch_reviewer_caps_total_questions_and_represents_each_task(
    approved_rpa_review: RpaReviewDecision,
    rpa_task_batch: RpaTaskBatch,
) -> None:
    first_task = rpa_task_batch.tasks[0]
    second_task = first_task.model_copy(
        update={"task_id": "T02", "order": 2, "task_name": "두 번째 과제"}
    )
    batch = RpaBusinessAnalysisBatch(
        title=rpa_task_batch.title,
        shared_context=rpa_task_batch.shared_context,
        task_segments=[first_task, second_task],
        reports=[_sparse_report(), _sparse_report()],
    )
    client = FakeOpenAI("unused", [approved_rpa_review, approved_rpa_review])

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
    assert len(questions) == MAX_QUESTIONS_PER_ROUND
    assert {question.task_id for question in questions} == {"T01", "T02"}
    assert any("'현업 확인 정리' 탭" in warning for warning in result["warnings"])
    # The form shows five, but every question stays with its task for the question sheet.
    assert sum(len(review.questions) for review in result["task_reviews"].values()) > MAX_QUESTIONS_PER_ROUND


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
        notion_parent_page_id="372470ae-ac6a-8080-b117-f9c711b09e8a",
    )

    client = FakeOpenAI(
        rpa_task_batch.tasks[0].source_text,
        [classification, rpa_task_batch, _sparse_report(), approved_rpa_review],
    )
    result = run_meeting_agent(
        str(audio),
        "meeting.wav",
        publish_to_notion=True,
        report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        settings=settings,
        openai_client=client,
        agent_runner=client,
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
    initial_client = FakeOpenAI(
        rpa_task_batch.tasks[0].source_text,
        [classification, rpa_task_batch, _sparse_report(), approved_rpa_review],
    )
    initial = run_meeting_agent(
        str(audio),
        "meeting.wav",
        report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        settings=Settings(),
        openai_client=initial_client,
        agent_runner=initial_client,
    )
    resume_client = FakeOpenAI("must-not-be-used", [rpa_report, approved_rpa_review])

    result = continue_rpa_analysis(
        initial,
        {
            "T01.process_steps": "ERP 조회부터 결과 저장까지 4단계입니다.",
            "T01.automation_scope": "자료 다운로드부터 정상 건 결과 저장까지입니다.",
        },
        settings=Settings(),
        agent_runner=resume_client,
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
        notion_parent_page_id="372470ae-ac6a-8080-b117-f9c711b09e8a",
        max_clarification_rounds=2,
    )
    initial_client = FakeOpenAI(
        rpa_task_batch.tasks[0].source_text,
        [classification, rpa_task_batch, _sparse_report(), approved_rpa_review],
    )
    initial = run_meeting_agent(
        str(audio),
        "meeting.wav",
        publish_to_notion=True,
        report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        settings=settings,
        openai_client=initial_client,
        agent_runner=initial_client,
        notion_client=notion,
    )

    resume_client = FakeOpenAI("unused", [approved_rpa_review])
    result = continue_rpa_analysis(
        initial,
        {},
        proceed_with_unknowns=True,
        settings=settings,
        agent_runner=resume_client,
        notion_client=notion,
    )

    assert result.status == PipelineStatus.COMPLETED_WITH_WARNING
    assert result.clarification_round == 2
    assert result.notion_publish_blocked is True
    assert any("Notion 자동 게시를 차단" in item for item in result.warnings)
    assert notion.pages.calls == []

    published = force_publish_to_notion(
        result,
        settings=settings,
        notion_client=notion,
    )

    assert published.status == PipelineStatus.COMPLETED_WITH_WARNING
    assert published.notion_publish_overridden is True
    assert published.notion_page_url == "https://notion.example/page"
    assert len(notion.pages.calls) == 1
    assert any("수동으로 해제" in item for item in published.warnings)


def test_open_checklist_items_become_questions_and_material_requests(rpa_report) -> None:
    from meeting_agent.workflows.rpa_review import checklist_material_requests

    checklist = [
        item.model_copy(update={"status": "일부 확인", "detail": "ERP 웹 접속", "missing": "ERP 로그인에 OTP를 쓰나요?"})
        if item.key == "system_access"
        else item.model_copy(update={"status": "미확인", "detail": ""})
        if item.key in ("screen_navigation", "test_environment")
        else item
        for item in rpa_report.dev_checklist
    ]
    report = rpa_report.model_copy(update={"dev_checklist": checklist})

    questions = {q.field: q for q in detect_rpa_gaps(report)}
    assert set(questions) == {"system_access", "screen_navigation", "test_environment"}
    assert questions["system_access"].question == "ERP 로그인에 OTP를 쓰나요?"
    assert questions["system_access"].priority == QuestionPriority.BLOCKING
    assert "확인된 내용: ERP 웹 접속" in questions["system_access"].reason
    assert questions["screen_navigation"].priority == QuestionPriority.IMPORTANT
    assert [m.description for m in checklist_material_requests(report)] == [
        "업무 수행 화면 녹화 또는 단계별 화면 캡처"
    ]


def test_checklist_replaces_overlapping_field_rules(rpa_report) -> None:
    # Systems and I/O are empty, but a confirmed checklist already covers what developers need.
    report = rpa_report.model_copy(update={"systems": [], "input_data": [], "security_considerations": []})
    assert detect_rpa_gaps(report) == []


def test_reviewer_keeps_its_questions_and_adds_checklist_materials(rpa_report) -> None:
    from meeting_agent.schemas import ClarificationQuestion, MaterialRequest, RpaReviewAction

    checklist = [
        item.model_copy(update={"status": "미확인", "detail": ""}) if item.key == "input_spec" else item
        for item in rpa_report.dev_checklist
    ]
    report = rpa_report.model_copy(update={"dev_checklist": checklist})
    reviewer = RpaReviewDecision(
        action=RpaReviewAction.ASK_USER, completeness_score=70, summary="판단 기준 확인 필요",
        questions=[ClarificationQuestion(field="tolerance", question="금액 허용 오차가 있나요?",
                                         reason="대사 판단 기준", priority="blocking")],
        material_requests=[MaterialRequest(description="비식별 처리한 입력 자료 샘플", reason="중복")],
    )
    client = FakeOpenAI(TRANSCRIPT, [reviewer])
    review = review_rpa_completeness({"report": report, "transcript": TRANSCRIPT}, client, "test")["rpa_review"]

    assert {q.field for q in review.questions} == {"tolerance", "input_spec"}
    assert [m.description for m in review.material_requests] == ["비식별 처리한 입력 자료 샘플"]


def test_reviewer_sees_the_questions_the_system_already_asks(rpa_report) -> None:
    from meeting_agent.schemas import RpaReviewAction

    checklist = [
        item.model_copy(update={"status": "미확인", "detail": ""}) if item.key == "decision_rules" else item
        for item in rpa_report.dev_checklist
    ]
    report = rpa_report.model_copy(update={"dev_checklist": checklist})
    client = FakeOpenAI(TRANSCRIPT, [RpaReviewDecision(action=RpaReviewAction.APPROVE, completeness_score=90, summary="검토")])
    review_rpa_completeness({"report": report, "transcript": TRANSCRIPT}, client, "test")

    prompt = client.responses.calls[0]["prompt"]
    asked = prompt.split("시스템이 이미 만든 질문")[1].split("기존 RPA 업무분석서")[0]
    # The reviewer is shown the checklist question so it does not ask it again under a new field name.
    assert '"field": "decision_rules"' in asked
