from __future__ import annotations

import pytest

from meeting_agent.errors import InputValidationError
from meeting_agent.transcript_input import (
    MAX_TRANSCRIPT_FILE_SIZE,
    decode_transcript_file,
)


def test_utf8_transcript_file_is_decoded() -> None:
    text = "회의 전사문입니다. 업무 단계와 담당자를 논의했습니다."
    assert decode_transcript_file(text.encode("utf-8"), "meeting.txt") == text


def test_cp949_transcript_file_is_decoded() -> None:
    text = "한글 전사문 파일입니다."
    assert decode_transcript_file(text.encode("cp949"), "meeting.md") == text


@pytest.mark.parametrize(
    ("content", "filename", "message"),
    [
        (b"", "meeting.txt", "비어"),
        (b"text", "meeting.pdf", "txt 또는 md"),
        (b"text\x00binary", "meeting.txt", "텍스트가 아닌"),
    ],
)
def test_invalid_transcript_file_is_rejected(
    content: bytes, filename: str, message: str
) -> None:
    with pytest.raises(InputValidationError, match=message):
        decode_transcript_file(content, filename)


def test_transcript_file_size_is_limited() -> None:
    with pytest.raises(InputValidationError, match="2MB"):
        decode_transcript_file(b"a" * (MAX_TRANSCRIPT_FILE_SIZE + 1), "large.txt")
