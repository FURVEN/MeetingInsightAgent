from __future__ import annotations

import pytest

from meeting_agent.errors import InputValidationError
from meeting_agent.workflows.input_validation import MAX_FILE_BYTES, validate_input
from meeting_agent.workflows.transcript_validation import validate_transcript


def test_supported_extension_is_case_insensitive(tmp_path) -> None:
    audio = tmp_path / "meeting.WAV"
    audio.write_bytes(b"fake-audio")
    result = validate_input(
        {"audio_path": str(audio), "original_filename": "meeting.WAV"}
    )
    assert result["current_step"] == "input_validated"


def test_unsupported_extension_is_rejected(tmp_path) -> None:
    audio = tmp_path / "meeting.txt"
    audio.write_bytes(b"not-audio")
    with pytest.raises(InputValidationError):
        validate_input({"audio_path": str(audio), "original_filename": "meeting.txt"})


def test_empty_file_is_rejected(tmp_path) -> None:
    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"")
    with pytest.raises(InputValidationError):
        validate_input({"audio_path": str(audio), "original_filename": "meeting.wav"})


def test_50mb_audio_file_is_accepted(tmp_path) -> None:
    audio = tmp_path / "meeting.wav"
    with audio.open("wb") as handle:
        handle.seek(MAX_FILE_BYTES - 1)
        handle.write(b"\0")

    result = validate_input(
        {"audio_path": str(audio), "original_filename": "meeting.wav"}
    )

    assert result["current_step"] == "input_validated"


def test_audio_file_over_50mb_is_rejected(tmp_path) -> None:
    audio = tmp_path / "meeting.wav"
    with audio.open("wb") as handle:
        handle.seek(MAX_FILE_BYTES)
        handle.write(b"\0")

    with pytest.raises(InputValidationError, match="50MB"):
        validate_input({"audio_path": str(audio), "original_filename": "meeting.wav"})


def test_short_transcript_is_invalid() -> None:
    result = validate_transcript({"transcript": "짧은 회의"}, min_length=30)
    assert result["transcript_valid"] is False
    assert result["transcript_warnings"]


def test_valid_transcript_can_continue() -> None:
    transcript = "오늘은 신규 서비스의 개발 범위와 각 담당자의 일정을 확정하기 위해 회의를 진행합니다."
    result = validate_transcript({"transcript": transcript}, min_length=30)
    assert result["transcript_valid"] is True


def test_repeated_segments_add_warning() -> None:
    transcript = "테스트입니다. 테스트입니다. 테스트입니다. 다른 문장입니다."
    result = validate_transcript({"transcript": transcript}, min_length=10)
    assert any("반복" in warning for warning in result["transcript_warnings"])
