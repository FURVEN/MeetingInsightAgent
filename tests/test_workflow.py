from __future__ import annotations

from meeting_agent.config import Settings
from meeting_agent.schemas import (
    CitedReport,
    InputMode,
    WorkflowState,
    MeetingClassification,
    MeetingReport,
    MeetingType,
    PipelineStatus,
    ReportTemplate,
    RpaBusinessAnalysisReport,
    RpaBusinessAnalysisBatch,
    RpaReviewDecision,
    RpaTaskBatch,
    RpaTaskSegment,
)
from meeting_agent.workflows import MeetingWorkflow
from meeting_agent.workflows.report_generation import segment_rpa_tasks

from conftest import FakeOpenAI


TRANSCRIPT = (
    "오늘 회의에서는 신규 서비스 PoC 범위를 논의했습니다. "
    "민수는 금요일까지 화면 초안을 만들고, 이후 API 연결을 진행하기로 결정했습니다."
)


def _initial_state(
    audio_path: str,
    publish: bool = False,
    report_template: ReportTemplate = ReportTemplate.MEETING,
) -> WorkflowState:
    return {
        "request_id": "test-request",
        "audio_path": audio_path,
        "original_filename": "meeting.wav",
        "input_mode": InputMode.AUDIO,
        "publish_to_notion": publish,
        "report_template": report_template,
        "retry_count": 0,
        "warnings": [],
        "errors": [],
        "status": PipelineStatus.RUNNING,
    }


def _run(
    settings: Settings,
    client: FakeOpenAI,
    state: WorkflowState,
    notion_client=None,
) -> WorkflowState:
    workflow = MeetingWorkflow(
        settings,
        client,
        client,
        chat_model=settings.openai_chat_model,
        transcribe_model=settings.openai_transcribe_model,
        notion_client=notion_client,
    )
    return workflow.run(state)


def test_happy_path_reaches_completed(
    tmp_path, classification: MeetingClassification, report: MeetingReport
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    client = FakeOpenAI(TRANSCRIPT, [classification, report])
    result = _run(Settings(), client, _initial_state(str(audio)))

    assert result["status"] == PipelineStatus.COMPLETED
    assert result["report_markdown"].startswith("# 신규 서비스 개발 회의")
    assert result["retry_count"] == 0


def test_invalid_transcript_stops_before_llm(tmp_path) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    client = FakeOpenAI("너무 짧음", [])
    result = _run(
        Settings(min_transcript_length=30), client, _initial_state(str(audio))
    )

    assert result["status"] == PipelineStatus.FAILED
    assert result["errors"]
    assert client.responses.calls == []


def test_invalid_report_is_revised_once(
    tmp_path, classification: MeetingClassification, report: MeetingReport
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    invalid = report.model_copy(update={"meeting_type": MeetingType.OTHER})
    client = FakeOpenAI(TRANSCRIPT, [classification, invalid, report])
    result = _run(Settings(max_report_retries=1), client, _initial_state(str(audio)))

    assert result["status"] == PipelineStatus.COMPLETED
    assert result["retry_count"] == 1
    assert len(client.responses.calls) == 3


def test_persistently_invalid_report_exits_with_warning(
    tmp_path, classification: MeetingClassification, report: MeetingReport
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    invalid = report.model_copy(update={"meeting_type": MeetingType.OTHER})
    client = FakeOpenAI(TRANSCRIPT, [classification, invalid, invalid])
    result = _run(Settings(max_report_retries=1), client, _initial_state(str(audio)))

    assert result["status"] == PipelineStatus.COMPLETED_WITH_WARNING
    assert result["retry_count"] == 1
    assert result["report_markdown"]


def test_notion_failure_preserves_markdown(
    tmp_path, classification: MeetingClassification, report: MeetingReport
) -> None:
    class FailingPages:
        def create(self, **kwargs):
            raise RuntimeError("notion unavailable")

    class FailingNotion:
        pages = FailingPages()

    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    settings = Settings(
        enable_notion_publish=True,
        notion_token="secret",
        notion_parent_page_id="372470ae-ac6a-8080-b117-f9c711b09e8a",
    )
    client = FakeOpenAI(TRANSCRIPT, [classification, report])
    result = _run(
        settings,
        client,
        _initial_state(str(audio), publish=True),
        notion_client=FailingNotion(),
    )

    assert result["status"] == PipelineStatus.COMPLETED_WITH_WARNING
    assert result["report_markdown"]
    assert any("Notion 게시에 실패" in warning for warning in result["warnings"])


def test_rpa_template_generates_rpa_analysis(
    tmp_path,
    classification: MeetingClassification,
    rpa_report: RpaBusinessAnalysisReport,
    approved_rpa_review: RpaReviewDecision,
    rpa_task_batch: RpaTaskBatch,
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    client = FakeOpenAI(
        rpa_task_batch.tasks[0].source_text,
        [classification, rpa_task_batch, rpa_report, approved_rpa_review],
    )
    result = _run(
        Settings(),
        client,
        _initial_state(
            str(audio),
            report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        ),
    )

    assert result["status"] == PipelineStatus.COMPLETED
    assert isinstance(result["report"], RpaBusinessAnalysisBatch)
    assert len(result["report"].reports) == 1
    assert "## 3. 현행 업무(AS-IS)" in result["report_markdown"]
    assert client.responses.calls[1]["output_type"] is RpaTaskBatch
    assert client.responses.calls[2]["output_type"] is CitedReport[RpaBusinessAnalysisReport]
    assert result["rpa_review"].completeness_score == 95


def test_one_transcript_generates_one_report_per_rpa_task(
    tmp_path,
    classification: MeetingClassification,
    rpa_report: RpaBusinessAnalysisReport,
    approved_rpa_review: RpaReviewDecision,
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    task_batch = RpaTaskBatch(
        title="재무팀 자동화 과제 분석",
        shared_context=["재무팀 공통 업무입니다."],
        tasks=[
            RpaTaskSegment(
                task_id="first",
                order=1,
                task_name="거래내역 다운로드",
                source_text="첫 번째 과제는 ERP에서 거래내역 파일을 다운로드하는 업무입니다.",
                segmentation_reason="첫 번째 과제로 명시되었습니다.",
            ),
            RpaTaskSegment(
                task_id="second",
                order=2,
                task_name="거래내역 대사",
                source_text="두 번째 과제는 은행 자료와 ERP 자료를 비교하는 업무입니다.",
                segmentation_reason="두 번째 과제로 명시되었습니다.",
            ),
        ],
    )
    first_report = rpa_report.model_copy(
        update={
            "title": "거래내역 다운로드 RPA 분석",
            "process_name": "거래내역 다운로드",
        }
    )
    client = FakeOpenAI(
        " ".join(s.source_text for s in task_batch.tasks),
        [
            classification,
            task_batch,
            first_report,
            rpa_report,
            approved_rpa_review,
            approved_rpa_review,
        ],
    )
    result = _run(
        Settings(),
        client,
        _initial_state(
            str(audio), report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS
        ),
    )

    assert result["status"] == PipelineStatus.COMPLETED
    assert len(result["report"].reports) == 2
    assert [task.task_id for task in result["rpa_task_batch"].tasks] == ["T01", "T02"]
    assert "RPA 과제 **2개**" in result["report_markdown"]
    assert "## T01 · 거래내역 다운로드" in result["report_markdown"]
    assert "## T02 · 거래내역 대사" in result["report_markdown"]
    assert len(client.responses.calls) == 6


def test_rpa_task_segmentation_truncates_over_limit_with_warning() -> None:
    task_batch = RpaTaskBatch(
        title="다과제 분석",
        tasks=[
            RpaTaskSegment(
                task_id=f"raw-{index}",
                order=index,
                task_name=f"과제 {index}",
                source_text=f"과제 {index}의 충분한 업무 설명입니다.",
                segmentation_reason="업무 목적이 다릅니다.",
            )
            for index in range(1, 4)
        ],
    )
    client = FakeOpenAI("unused", [task_batch])

    result = segment_rpa_tasks(
        {"transcript": " ".join(t.source_text for t in task_batch.tasks), "warnings": []},
        client,
        "test-model",
        max_tasks=2,
    )

    assert [task.task_id for task in result["rpa_task_batch"].tasks] == ["T01", "T02"]
    assert any(
        "3개 중" in warning and "2개만" in warning for warning in result["warnings"]
    )


def test_rpa_with_lasting_validation_errors_still_reaches_questions(
    tmp_path,
    classification: MeetingClassification,
    rpa_report: RpaBusinessAnalysisReport,
    rpa_task_batch: RpaTaskBatch,
    approved_rpa_review: RpaReviewDecision,
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    broken = rpa_report.model_copy(update={"business_rules": ["   "]})  # an empty item fails validation
    checklist = [
        item.model_copy(update={"status": "미확인", "detail": ""}) if item.key == "exception_handling" else item
        for item in rpa_report.dev_checklist
    ]
    broken = broken.model_copy(update={"dev_checklist": checklist})
    client = FakeOpenAI(
        rpa_task_batch.tasks[0].source_text,
        [classification, rpa_task_batch, broken, broken, approved_rpa_review],
    )
    result = _run(
        Settings(max_report_retries=1),
        client,
        _initial_state(str(audio), report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS),
    )

    assert result["status"] == PipelineStatus.NEEDS_INPUT
    assert client.responses.calls[-1]["agent_name"] == "RPA Completeness Reviewer"
    assert any(q.field == "T01.exception_handling" for q in result["rpa_review"].questions)
    assert result["notion_publish_blocked"] is True
    assert "자동 수정 후에도 일부 검증 항목이 남았습니다" in " ".join(result["warnings"])
