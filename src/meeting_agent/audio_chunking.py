"""Prepare large audio uploads for the OpenAI Transcriptions API."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from meeting_agent.errors import TranscriptionError


TRANSCRIPTION_API_MAX_BYTES = 25 * 1024 * 1024
CHUNK_DURATION_SECONDS = 20 * 60
CHUNK_AUDIO_BITRATE = "64k"


@contextmanager
def audio_parts_for_transcription(audio_path: str | Path) -> Iterator[list[Path]]:
    """Yield API-sized audio parts and remove generated parts afterward."""

    source = Path(audio_path)
    if source.stat().st_size <= TRANSCRIPTION_API_MAX_BYTES:
        yield [source]
        return

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise TranscriptionError(
            "25MB를 초과한 음성 파일을 처리하려면 FFmpeg가 필요합니다. "
            "FFmpeg를 설치하거나 25MB 이하 파일을 사용해 주세요."
        )

    with TemporaryDirectory(prefix="meeting-agent-audio-") as temporary_directory:
        output_pattern = Path(temporary_directory) / "part_%03d.mp3"
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-codec:a",
            "libmp3lame",
            "-b:a",
            CHUNK_AUDIO_BITRATE,
            "-f",
            "segment",
            "-segment_time",
            str(CHUNK_DURATION_SECONDS),
            "-reset_timestamps",
            "1",
            str(output_pattern),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise TranscriptionError(
                "큰 음성 파일을 전사용으로 분할하지 못했습니다. "
                "파일이 손상되지 않았는지 확인해 주세요."
            ) from exc

        parts = sorted(Path(temporary_directory).glob("part_*.mp3"))
        if not parts:
            raise TranscriptionError("음성 파일에서 전사용 구간을 만들지 못했습니다.")
        if any(part.stat().st_size > TRANSCRIPTION_API_MAX_BYTES for part in parts):
            raise TranscriptionError(
                "분할된 음성 구간이 전사 API의 25MB 제한을 초과했습니다."
            )

        yield parts
