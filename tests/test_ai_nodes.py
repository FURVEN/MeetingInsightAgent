from __future__ import annotations

from types import SimpleNamespace

import pytest
from agents import Agent

from meeting_agent.agents.runtime import (
    OpenAIAgentRunner,
    fast_reasoning_effort,
    model_settings_for,
)
from meeting_agent.config import CHAT_MODELS, Settings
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


def test_sdk_malformed_classification_retries_then_falls_back() -> None:
    from agents.exceptions import ModelBehaviorError

    parsed = MeetingClassification(
        meeting_type=MeetingType.PROJECT, confidence=0.9, reason="프로젝트 회의입니다."
    )
    state = {"transcript": "분류 가능한 충분히 긴 회의 전사문입니다.", "warnings": []}

    recovered = FakeOpenAI("unused", [ModelBehaviorError("Invalid JSON"), parsed])
    assert classify_meeting(state, recovered, "test-model")["classification"] == parsed
    assert len(recovered.responses.calls) == 2

    exhausted = FakeOpenAI("unused", [ModelBehaviorError("Invalid JSON")] * 2)
    result = classify_meeting(state, exhausted, "test-model")
    assert result["classification"].meeting_type == MeetingType.OTHER
    assert result["warnings"]


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, {}, "API 키 인증.*HTTP 401"),
        (404, {}, "gpt-6.1-sol을 사용할 수 없습니다.*HTTP 404"),
        (429, {"code": "insufficient_quota"}, "할당량"),
    ],
)
def test_classification_api_failure_names_cause_without_echoing_response(status, body, expected) -> None:
    import httpx
    from openai import APIStatusError

    from meeting_agent.errors import ClassificationError

    response = httpx.Response(status, request=httpx.Request("POST", "https://api.openai.com"))
    client = FakeOpenAI("unused", [APIStatusError("private detail", response=response, body=body)])
    state = {"transcript": "분류 가능한 충분히 긴 회의 전사문입니다.", "request_id": "req-42"}

    with pytest.raises(ClassificationError, match=f"{expected}.*req-42") as caught:
        classify_meeting(state, client, "gpt-6.1-sol")
    assert "private detail" not in str(caught.value)
    assert len(client.responses.calls) == 1


@pytest.mark.parametrize(("env_key", "disabled"), [(None, True), ("  ", True), ("sk-env", False)])
def test_tracing_runs_only_when_sdk_can_export(monkeypatch, env_key, disabled) -> None:
    if env_key is None:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    else:
        monkeypatch.setenv("OPENAI_API_KEY", env_key)
    assert OpenAIAgentRunner("ui-key")._run_config.tracing_disabled is disabled


def test_latest_gpt_model_is_the_default() -> None:
    assert Settings(_env_file=None).openai_chat_model == "gpt-5.6-terra"
    assert CHAT_MODELS == ("gpt-5.6-terra", "gpt-6.1-sol")


@pytest.mark.parametrize(
    ("model", "effort"),
    [
        ("gpt-5.6-terra", "none"),  # rejects "minimal"; would default to "medium"
        ("gpt-5.4", "none"),  # rejects "minimal" with HTTP 400; "none" is also its default
        ("gpt-5.4-2026-03-05", "none"),  # a dated snapshot of the same model
        ("gpt-6.1-sol", "low"),  # rejects "none"/"minimal" with HTTP 400
        (" GPT-6.1-SOL ", "low"),
        ("gpt-5.6-sol", "none"),
    ],
)
def test_known_models_use_fastest_supported_reasoning_effort(model, effort) -> None:
    assert model_settings_for(model).reasoning.effort == effort


@pytest.mark.parametrize("model", ["gpt-5.4-nano", "gpt-5.4-pro", "gpt-5.6-luna", "gpt-6.1-terra", "gpt-6-sol", "test-model"])
def test_unverified_models_leave_reasoning_to_api_default(model) -> None:
    assert model_settings_for(model).reasoning is None


def test_every_selectable_chat_model_has_an_explicit_reasoning_entry() -> None:
    # Adding a model to the UI list must come with a deliberate entry: a verified effort,
    # or None while its supported efforts are still being checked against the API.
    from meeting_agent.agents.runtime import FAST_REASONING_EFFORTS

    for model in CHAT_MODELS:
        assert model in FAST_REASONING_EFFORTS, model


@pytest.mark.parametrize(("model", "effort"), [("gpt-6.1-sol", "low"), ("gpt-5.6-terra", "none")])
def test_classification_sends_model_reasoning_effort(model, effort) -> None:
    parsed = MeetingClassification(
        meeting_type=MeetingType.PROJECT,
        confidence=0.9,
        reason="프로젝트 과제 설명 회의입니다.",
    )
    client = FakeOpenAI("unused", [parsed])

    classify_meeting(
        {"transcript": "프로젝트 과제를 설명하는 충분히 긴 전사문입니다."},
        client,
        model,
    )

    assert client.responses.calls[0]["agent_name"] == "Meeting Classifier"
    assert client.responses.calls[0]["reasoning_effort"] == effort


def test_report_agents_send_model_reasoning_effort() -> None:
    from meeting_agent.agents.reporters import create_meeting_writer_agent, create_rpa_analyst_agent

    for factory in (create_meeting_writer_agent, create_rpa_analyst_agent):
        assert factory("gpt-6.1-sol").model_settings.reasoning.effort == "low"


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


def test_model_selector_offers_gpt_56_terra_first_then_gpt_61_sol(monkeypatch) -> None:
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    monkeypatch.delenv("OPENAI_CHAT_MODEL", raising=False)
    ui = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    selector = next(box for box in ui.selectbox if box.label == "분석 모델")

    assert list(selector.options) == ["gpt-5.6-terra", "gpt-6.1-sol"]
    assert selector.value == "gpt-5.6-terra"
