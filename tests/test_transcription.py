from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

from meeting_agent.tools import transcription


class SequenceTranscriptions:
    def __init__(self, values: list[str]):
        self.values = list(values)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=self.values.pop(0))


def test_multiple_audio_parts_are_transcribed_in_order(tmp_path, monkeypatch) -> None:
    source = tmp_path / "meeting.mp4"
    source.write_bytes(b"source")
    first = tmp_path / "part_000.mp3"
    second = tmp_path / "part_001.mp3"
    first.write_bytes(b"first")
    second.write_bytes(b"second")

    @contextmanager
    def fake_audio_parts(_audio_path):
        yield [first, second]

    monkeypatch.setattr(
        transcription, "audio_parts_for_transcription", fake_audio_parts
    )
    transcriptions = SequenceTranscriptions(
        ["첫 번째 구간의 회의 내용입니다.", "두 번째 구간의 회의 내용입니다."]
    )
    client = SimpleNamespace(audio=SimpleNamespace(transcriptions=transcriptions))

    result = transcription.transcribe_audio(
        {"audio_path": str(source)}, client, "gpt-transcribe"
    )

    assert result["transcript"] == (
        "첫 번째 구간의 회의 내용입니다.\n\n두 번째 구간의 회의 내용입니다."
    )
    assert "prompt" not in transcriptions.calls[0]
    assert transcriptions.calls[1]["prompt"] == "첫 번째 구간의 회의 내용입니다."
    assert len(transcriptions.calls) == 2
