from __future__ import annotations

from meeting_agent.config import Settings
from meeting_agent.schemas import (
    InputMode,
    MeetingClassification,
    MeetingReport,
    PipelineStatus,
    ReportTemplate,
    RpaBusinessAnalysisReport,
    RpaBusinessAnalysisBatch,
    RpaReviewDecision,
    RpaTaskBatch,
)
from meeting_agent.service import (
    run_meeting_agent,
    run_transcript_agent,
)

from conftest import FakeOpenAI


def test_service_converts_known_error_to_result(tmp_path) -> None:
    invalid = tmp_path / "meeting.txt"
    invalid.write_text("not audio", encoding="utf-8")
    client = FakeOpenAI("", [])
    result = run_meeting_agent(
        str(invalid),
        "meeting.txt",
        settings=Settings(),
        openai_client=client,
        agent_runner=client,
    )
    assert result.status == PipelineStatus.FAILED
    assert "지원하지 않는 파일 형식" in result.errors[0]


def test_service_requires_api_key_without_injected_client(tmp_path) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    result = run_meeting_agent(
        str(audio),
        "meeting.wav",
        settings=Settings(openai_api_key=None),
    )
    assert result.status == PipelineStatus.FAILED
    assert "API 키" in result.errors[0]


def test_service_preserves_selected_rpa_template(
    tmp_path,
    classification: MeetingClassification,
    rpa_report: RpaBusinessAnalysisReport,
    approved_rpa_review: RpaReviewDecision,
    rpa_task_batch: RpaTaskBatch,
) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    transcript = (
        "담당자가 매일 ERP에서 거래내역을 내려받고 은행 자료와 비교합니다. "
        "정상 건은 자동화하고 부분 입금 건은 사람이 확인해야 합니다."
    )
    client = FakeOpenAI(
        transcript,
        [classification, rpa_task_batch, rpa_report, approved_rpa_review],
    )
    result = run_meeting_agent(
        str(audio),
        "meeting.wav",
        report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        settings=Settings(),
        openai_client=client,
        agent_runner=client,
    )
    assert result.status == PipelineStatus.COMPLETED
    assert result.report_template == ReportTemplate.RPA_BUSINESS_ANALYSIS
    assert isinstance(result.report, RpaBusinessAnalysisBatch)
    assert len(result.report.reports) == 1
    assert "현행 프로세스 단계" in (result.report_markdown or "")


def test_existing_transcript_skips_audio_transcription(
    classification: MeetingClassification,
    report: MeetingReport,
) -> None:
    transcript = (
        "오늘 회의에서는 신규 서비스의 개발 범위와 담당 일정을 논의했습니다. "
        "민수는 금요일까지 화면 초안을 작성하고 API 연결을 준비하기로 했습니다."
    )
    client = FakeOpenAI("audio-must-not-be-used", [classification, report])

    result = run_transcript_agent(
        transcript,
        settings=Settings(),
        agent_runner=client,
    )

    assert result.status == PipelineStatus.COMPLETED
    assert result.input_mode == InputMode.TRANSCRIPT
    assert result.transcript == transcript
    assert client.audio.transcriptions.calls == []
    assert len(client.responses.calls) == 2


def test_short_existing_transcript_stops_before_llm() -> None:
    client = FakeOpenAI("audio-must-not-be-used", [])

    result = run_transcript_agent(
        "너무 짧음",
        settings=Settings(min_transcript_length=30),
        agent_runner=client,
    )

    assert result.status == PipelineStatus.FAILED
    assert result.input_mode == InputMode.TRANSCRIPT
    assert client.audio.transcriptions.calls == []
    assert client.responses.calls == []


def test_existing_transcript_supports_rpa_batch_without_stt(
    classification: MeetingClassification,
    rpa_task_batch: RpaTaskBatch,
    rpa_report: RpaBusinessAnalysisReport,
    approved_rpa_review: RpaReviewDecision,
) -> None:
    transcript = (
        "첫 번째 과제는 ERP 거래내역을 내려받아 은행 자료와 비교하는 업무입니다. "
        "정상 건은 자동 처리하고 부분 입금은 사람이 확인합니다."
    )
    client = FakeOpenAI(
        "audio-must-not-be-used",
        [classification, rpa_task_batch, rpa_report, approved_rpa_review],
    )

    result = run_transcript_agent(
        transcript,
        report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
        settings=Settings(),
        agent_runner=client,
    )

    assert result.status == PipelineStatus.COMPLETED
    assert isinstance(result.report, RpaBusinessAnalysisBatch)
    assert result.rpa_task_batch == rpa_task_batch
    assert client.audio.transcriptions.calls == []
