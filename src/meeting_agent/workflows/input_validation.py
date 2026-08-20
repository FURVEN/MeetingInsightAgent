"""Deterministic uploaded-audio validation step."""

from __future__ import annotations

from pathlib import Path

from meeting_agent.errors import InputValidationError
from meeting_agent.schemas import WorkflowState


ALLOWED_EXTENSIONS = {".mp3", ".wav", ".m4a", ".mp4", ".webm"}
MAX_FILE_BYTES = 50 * 1024 * 1024


def validate_input(state: WorkflowState) -> dict:
    path = Path(state.get("audio_path", ""))
    original_filename = state.get("original_filename", path.name)
    extension = Path(original_filename).suffix.lower()

    if not path.is_file():
        raise InputValidationError("업로드한 음성 파일을 찾을 수 없습니다.")
    if extension not in ALLOWED_EXTENSIONS:
        supported = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise InputValidationError(
            f"지원하지 않는 파일 형식입니다. 지원 형식: {supported}"
        )

    size = path.stat().st_size
    if size <= 0:
        raise InputValidationError("업로드한 파일이 비어 있습니다.")
    if size > MAX_FILE_BYTES:
        raise InputValidationError(
            "파일 크기가 50MB를 초과합니다. 더 작은 파일을 사용해 주세요."
        )

    return {"current_step": "input_validated"}
