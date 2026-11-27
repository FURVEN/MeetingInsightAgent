from datetime import date

import pytest

from conftest import FakeOpenAI
from meeting_agent.errors import InputValidationError
from meeting_agent.interview_bundle import prepare_interviews
from meeting_agent.schemas import PipelineResult, PipelineStatus


def test_mixed_sources_order_and_attribution():
    client = FakeOpenAI("음성 발언", [])
    files = [("회의.txt", None, "날짜 미상 발언".encode()),
             ("회의.wav", date(2026, 11, 2), b"audio"),
             ("회의.txt", date(2026, 11, 1), "첫 인터뷰".encode("cp949"))]
    text, sources = prepare_interviews(files, client, "test", 1, lambda _: None)
    assert [text[s.start:s.end] for s in sources] == ["첫 인터뷰", "음성 발언", "날짜 미상 발언"]
    result = PipelineResult(request_id="test", status=PipelineStatus.COMPLETED,
                            transcript=text, interview_sources=sources)
    assert result.transcript_source_label("음성 발언") == "자료 2 · 2026-11-02 · 회의.wav"
    assert len(client.audio.transcriptions.calls) == 1


def test_invalid_file_is_identified_before_transcribing():
    client = FakeOpenAI("unused", [])
    with pytest.raises(InputValidationError, match="자료 2.*빈.txt"):
        prepare_interviews([("회의.wav", None, b"audio"), ("빈.txt", None, b"")],
                           client, "test", 1, lambda _: None)
    assert not client.audio.transcriptions.calls
