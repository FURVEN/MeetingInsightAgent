"""Validation and decoding helpers for user-provided transcript files."""

from __future__ import annotations

from pathlib import Path

from meeting_agent.errors import InputValidationError


SUPPORTED_TRANSCRIPT_EXTENSIONS = {".txt", ".md"}
MAX_TRANSCRIPT_FILE_SIZE = 2 * 1024 * 1024


def decode_transcript_file(content: bytes, filename: str) -> str:
    """Decode a small UTF-8 or CP949 transcript file into normalized text."""

    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_TRANSCRIPT_EXTENSIONS:
        raise InputValidationError("전사문 파일은 txt 또는 md 형식만 지원합니다.")
    if not content:
        raise InputValidationError("전사문 파일이 비어 있습니다.")
    if len(content) > MAX_TRANSCRIPT_FILE_SIZE:
        raise InputValidationError("전사문 파일은 2MB 이하만 사용할 수 있습니다.")
    if b"\x00" in content:
        raise InputValidationError("텍스트가 아닌 전사문 파일은 사용할 수 없습니다.")

    for encoding in ("utf-8-sig", "cp949"):
        try:
            transcript = content.decode(encoding).strip()
            break
        except UnicodeDecodeError:
            continue
    else:
        raise InputValidationError(
            "전사문 파일을 읽지 못했습니다. UTF-8 또는 CP949 텍스트로 저장해 주세요."
        )

    if not transcript:
        raise InputValidationError("전사문 파일에 분석할 텍스트가 없습니다.")
    return transcript
