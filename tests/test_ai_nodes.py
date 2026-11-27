from __future__ import annotations

from types import SimpleNamespace

from agents import Agent

from meeting_agent.agents.runtime import OpenAIAgentRunner, model_settings_for
from meeting_agent.config import Settings
from meeting_agent.prompts import CLASSIFICATION_MAX_CHARS, classification_input
from meeting_agent.workflows.classification import classify_meeting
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
    assert Settings(_env_file=None).openai_chat_model == "gpt-6.1-sol"


def test_gpt_56_requests_preserve_non_reasoning_baseline() -> None:
    assert model_settings_for("gpt-5.6-sol").reasoning.effort == "none"
    assert model_settings_for("gpt-5.4-nano").reasoning is None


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

    assert client.responses.calls[0]["agent_name"] == "Meeting Classifier"


def test_long_transcript_classification_uses_bounded_head_and_tail_sample() -> None:
    transcript = "앞" * 4_000 + "중간표식" + "뒤" * 4_000

    prompt = classification_input(transcript)

    assert "분류용 전사문 중략" in prompt
    assert "중간표식" not in prompt
    assert "앞" * 20 in prompt
    assert "뒤" * 20 in prompt
    assert len(prompt) < CLASSIFICATION_MAX_CHARS + 700


def test_agents_sdk_runner_records_latency_and_usage(monkeypatch) -> None:
    parsed = MeetingClassification(
        meeting_type=MeetingType.PROJECT,
        confidence=0.9,
        reason="프로젝트 회의입니다.",
    )

    def fake_run_sync(*args, **kwargs):
        return SimpleNamespace(
            final_output=parsed,
            context_wrapper=SimpleNamespace(
                usage=SimpleNamespace(
                    input_tokens=120,
                    output_tokens=30,
                    total_tokens=150,
                )
            ),
        )

    monkeypatch.setattr(
        "meeting_agent.agents.runtime.Runner.run_sync",
        fake_run_sync,
    )
    runner = OpenAIAgentRunner("test-key", timeout_seconds=30)
    agent = Agent(
        name="Metric Test Agent",
        instructions="테스트",
        model="test-model",
        output_type=MeetingClassification,
    )

    result = runner.run(agent, "테스트 입력", MeetingClassification)

    assert result == parsed
    assert len(runner.metrics) == 1
    assert runner.metrics[0].agent_name == "Metric Test Agent"
    assert runner.metrics[0].total_tokens == 150


def test_report_request_schema_omits_defaults_but_keeps_fields_required():
    from meeting_agent.agents.reporters import create_meeting_writer_agent, create_rpa_analyst_agent
    for factory in (create_meeting_writer_agent, create_rpa_analyst_agent):
        schema = factory("test").output_type.json_schema()
        for obj in schema["$defs"].values():
            fields = obj.get("properties", {})
            assert all("default" not in field for field in fields.values())
            assert set(fields) == set(obj.get("required", []))


def test_writer_retries_malformed_output_once(classification, report):
    from agents.exceptions import ModelBehaviorError
    from meeting_agent.workflows.report_generation import generate_report

    runner = FakeOpenAI("", [ModelBehaviorError("invalid output"), report])
    state = {"transcript": "전사문 테스트", "classification": classification, "request_id": "test"}
    assert generate_report(state, runner, "test")["report"] == report
    assert len(runner.responses.calls) == 2


def test_writer_reports_api_quota_without_echoing_response(classification):
    import httpx
    import pytest
    from openai import RateLimitError
    from meeting_agent.errors import ReportGenerationError
    from meeting_agent.workflows.report_generation import generate_report

    response = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.com"))
    error = RateLimitError("private detail", response=response, body={"code": "insufficient_quota"})
    runner = FakeOpenAI("", [error])
    state = {"transcript": "전사문 테스트", "classification": classification, "request_id": "trace-123"}
    with pytest.raises(ReportGenerationError, match="할당량.*trace-123") as caught:
        generate_report(state, runner, "test")
    assert "private detail" not in str(caught.value)
    assert len(runner.responses.calls) == 1
