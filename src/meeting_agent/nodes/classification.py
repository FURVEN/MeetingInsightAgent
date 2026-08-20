"""Meeting classification using OpenAI Structured Outputs."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from meeting_agent.config import response_reasoning_options
from meeting_agent.errors import ClassificationError
from meeting_agent.prompts import CLASSIFICATION_SYSTEM_PROMPT, classification_input
from meeting_agent.schemas import MeetingAgentState, MeetingClassification, MeetingType


def _parse_classification(client: Any, model: str, transcript: str) -> MeetingClassification:
    response = client.responses.parse(
        model=model,
        **response_reasoning_options(model),
        input=[
            {"role": "system", "content": CLASSIFICATION_SYSTEM_PROMPT},
            {"role": "user", "content": classification_input(transcript)},
        ],
        text_format=MeetingClassification,
    )
    parsed = getattr(response, "output_parsed", None)
    if parsed is None:
        raise ValueError("구조화된 분류 결과가 없습니다.")
    if isinstance(parsed, MeetingClassification):
        return parsed
    return MeetingClassification.model_validate(parsed)


def classify_meeting(state: MeetingAgentState, client: Any, model: str) -> dict:
    last_parse_error: Exception | None = None
    for _ in range(2):
        try:
            classification = _parse_classification(client, model, state["transcript"])
            return {
                "classification": classification,
                "current_step": "classified",
            }
        except (ValidationError, ValueError, TypeError, AttributeError) as exc:
            last_parse_error = exc
        except Exception as exc:
            raise ClassificationError(
                "회의 유형 분류에 실패했습니다. API 키와 모델 설정을 확인해 주세요."
            ) from exc

    warning = "회의 유형의 구조화 결과를 확인할 수 없어 '기타'로 처리했습니다."
    if last_parse_error is None:
        warning = "회의 유형을 분류하지 못해 '기타'로 처리했습니다."
    return {
        "classification": MeetingClassification(
            meeting_type=MeetingType.OTHER,
            confidence=0.0,
            reason="구조화된 분류 결과를 얻지 못했습니다.",
        ),
        "warnings": [*state.get("warnings", []), warning],
        "current_step": "classified",
    }
