"""Workflow step for meeting classification by a specialist agent."""

from __future__ import annotations

import logging

from agents.exceptions import ModelBehaviorError
from openai import APIStatusError
from pydantic import ValidationError

from meeting_agent.agents.classifier import create_classifier_agent
from meeting_agent.agents.runtime import AgentRunner
from meeting_agent.errors import ClassificationError, openai_failure_reason
from meeting_agent.prompts import classification_input
from meeting_agent.schemas import MeetingClassification, MeetingType, WorkflowState


logger = logging.getLogger(__name__)

# Malformed structured output is retried once, then falls back to OTHER. The Agents SDK
# reports schema mismatches as ModelBehaviorError, so it must be handled like ValidationError.
MALFORMED_OUTPUT_ERRORS = (
    ModelBehaviorError,
    ValidationError,
    ValueError,
    TypeError,
    AttributeError,
)


def _parse_classification(
    runner: AgentRunner, model: str, transcript: str
) -> MeetingClassification:
    return runner.run(
        create_classifier_agent(model),
        classification_input(transcript),
        MeetingClassification,
    )


def classify_meeting(state: WorkflowState, runner: AgentRunner, model: str) -> dict:
    last_parse_error: Exception | None = None
    for _ in range(2):
        try:
            classification = _parse_classification(runner, model, state["transcript"])
            return {
                "classification": classification,
                "current_step": "classified",
            }
        except MALFORMED_OUTPUT_ERRORS as exc:
            last_parse_error = exc
            logger.warning(
                "classification_output_invalid request_id=%s model=%s exception=%s",
                state.get("request_id"), model, type(exc).__name__,
            )
        except Exception as exc:
            status = exc.status_code if isinstance(exc, APIStatusError) else None
            logger.warning(
                "classification_failed request_id=%s model=%s exception=%s status=%s code=%s",
                state.get("request_id"), model, type(exc).__name__, status,
                getattr(exc, "code", None),
            )
            reason = openai_failure_reason(exc, model) or (
                "회의 유형 분류에 실패했습니다. API 키와 모델 설정을 확인해 주세요."
            )
            raise ClassificationError(
                f"{reason} 요청 ID: {state.get('request_id', '미상')}"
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
