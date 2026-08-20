from __future__ import annotations

from meeting_agent.config import Settings, response_reasoning_options
from meeting_agent.nodes.classification import classify_meeting
from meeting_agent.schemas import MeetingClassification, MeetingType

from conftest import FakeOpenAI


def test_malformed_classification_falls_back_after_one_retry() -> None:
    client = FakeOpenAI("unused", [None, None])
    result = classify_meeting(
        {"transcript": "분류 가능한 충분히 긴 회의 전사문입니다.", "warnings": []},
        client,
        "test-model",
    )
    assert result["classification"].meeting_type == MeetingType.OTHER
    assert len(client.responses.calls) == 2
    assert result["warnings"]


def test_latest_gpt_model_is_the_default() -> None:
    assert Settings(_env_file=None).openai_chat_model == "gpt-5.6-sol"


def test_gpt_56_requests_preserve_non_reasoning_baseline() -> None:
    assert response_reasoning_options("gpt-5.6-sol") == {
        "reasoning": {"effort": "none"}
    }
    assert response_reasoning_options("gpt-5.4-nano") == {}


def test_classification_sends_reasoning_setting_for_gpt_56() -> None:
    parsed = MeetingClassification(
        meeting_type=MeetingType.PROJECT,
        confidence=0.9,
        reason="프로젝트 과제 설명 회의입니다.",
    )
    client = FakeOpenAI("unused", [parsed])

    classify_meeting(
        {"transcript": "프로젝트 과제를 설명하는 충분히 긴 전사문입니다."},
        client,
        "gpt-5.6-sol",
    )

    assert client.responses.calls[0]["reasoning"] == {"effort": "none"}
