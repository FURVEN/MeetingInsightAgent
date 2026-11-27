"""Prepare dated interview sources for a single analysis."""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from meeting_agent.errors import InputValidationError, MeetingAgentError
from meeting_agent.schemas import InterviewSource
from meeting_agent.tools.transcription import transcribe_audio
from meeting_agent.transcript_input import SUPPORTED_TRANSCRIPT_EXTENSIONS, decode_transcript_file
from meeting_agent.workflows.input_validation import ALLOWED_EXTENSIONS, MAX_FILE_BYTES


def prepare_interviews(
    files: list[tuple[str, date | None, bytes]],
    audio_client: object,
    transcribe_model: str,
    min_length: int,
    progress: Callable[[str], None],
    glossary: dict[str, str] | None = None,
) -> tuple[str, list[InterviewSource]]:
    prepared = []
    for index, (filename, day, content) in enumerate(files, 1):
        name = Path(filename).name
        suffix = Path(name).suffix.lower()
        label = f"자료 {index} · {day.isoformat() if day else '날짜 미상'} · {name}"
        if suffix in SUPPORTED_TRANSCRIPT_EXTENSIONS:
            try:
                text = decode_transcript_file(content, name)
            except InputValidationError as exc:
                raise InputValidationError(f"{label} — {exc}") from exc
        elif suffix in ALLOWED_EXTENSIONS and 0 < len(content) <= MAX_FILE_BYTES:
            text = None
        else:
            raise InputValidationError(f"{label} — 파일 형식과 크기를 확인하세요. 음성은 최대 50MB입니다.")
        prepared.append((day or date.max, label, suffix, content, text))

    blocks = []
    sources = []
    offset = 0
    total_text = 0
    with TemporaryDirectory() as tmp:
        for i, (_, label, suffix, content, text) in enumerate(sorted(prepared, key=lambda item: item[0])):
            if text is None:
                progress(f"{label} 전사 중")
                path = Path(tmp) / f"{i}{suffix}"
                path.write_bytes(content)
                try:
                    text = transcribe_audio({"audio_path": str(path), "glossary": glossary or {}}, audio_client, transcribe_model)["transcript"]
                except MeetingAgentError as exc:
                    raise InputValidationError(f"{label} — {exc}") from exc
                finally:
                    path.unlink(missing_ok=True)
            header = f"[{label}]\n"
            start = offset + len(header)
            sources.append(InterviewSource(label=label, start=start, end=start + len(text)))
            blocks.append(header + text)
            total_text += len(text)
            offset = start + len(text) + 2
    if total_text < min_length:
        raise InputValidationError(f"통합 전사문 본문은 최소 {min_length}자 이상이어야 합니다.")
    return "\n\n".join(blocks), sources
