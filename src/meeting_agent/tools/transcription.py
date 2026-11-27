"""OpenAI audio transcription tool boundary."""

from __future__ import annotations

from typing import Any

from meeting_agent.audio_chunking import audio_parts_for_transcription
from meeting_agent.errors import TranscriptionError
from meeting_agent.glossary import glossary_hint
from meeting_agent.schemas import WorkflowState


def transcribe_audio(state: WorkflowState, client: Any, model: str) -> dict:
    transcript_parts: list[str] = []
    hint = glossary_hint(state.get("glossary"))
    try:
        with audio_parts_for_transcription(state["audio_path"]) as audio_parts:
            for index, audio_path in enumerate(audio_parts):
                request: dict[str, Any] = {"model": model}
                # Confirmed terms steer recognition of system names; the previous chunk's
                # ending keeps context across splits.
                context = transcript_parts[-1][-(1000 - len(hint)):] if index and transcript_parts else ""
                prompt = "\n".join(part for part in (hint, context) if part)
                if prompt:
                    request["prompt"] = prompt

                with audio_path.open("rb") as audio_file:
                    response = client.audio.transcriptions.create(
                        **request,
                        file=audio_file,
                    )

                text = getattr(response, "text", None)
                if not text or not str(text).strip():
                    raise TranscriptionError(
                        f"음성 {index + 1}번째 구간에서 전사 결과를 얻지 못했습니다."
                    )
                transcript_parts.append(str(text).strip())
    except (OSError, IOError) as exc:
        raise TranscriptionError("음성 파일을 읽을 수 없습니다.") from exc
    except TranscriptionError:
        raise
    except Exception as exc:
        raise TranscriptionError(
            "음성 전사에 실패했습니다. API 키, 모델 접근 권한, 네트워크 상태를 확인해 주세요."
        ) from exc

    transcript = "\n\n".join(transcript_parts).strip()
    if not transcript:
        raise TranscriptionError("음성에서 전사 결과를 얻지 못했습니다.")

    return {
        "transcript": transcript,
        "current_step": "transcribed",
    }
