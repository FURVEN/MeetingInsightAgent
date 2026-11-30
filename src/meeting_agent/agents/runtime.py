"""Single execution boundary around the OpenAI Agents SDK Runner."""

from __future__ import annotations

import os
import re
from time import perf_counter
from typing import Protocol, TypeVar, cast

from agents import Agent, ModelSettings, RunConfig, RunHooks, Runner
from agents.models.openai_provider import OpenAIProvider
from openai.types.shared.reasoning import Reasoning
from openai.types.shared.reasoning_effort import ReasoningEffort
from pydantic import BaseModel

from meeting_agent.schemas import AgentCallMetric


StructuredOutput = TypeVar("StructuredOutput", bound=BaseModel)


# Lowest reasoning effort each model accepts, keeping the PoC on its fast baseline.
# Checked against the Responses API:
# - gpt-5.6-terra (2026-11-30): accepts none/low/medium/high/xhigh/max, rejects "minimal"
#   with HTTP 400, and runs at "medium" when no effort is sent. On the sample transcripts
#   "low" was no better than "none" and added revisions, so it stays at "none".
# - gpt-5.4 (2026-11-30): accepts none/low/medium/high/xhigh, rejects "minimal" with
#   HTTP 400, and runs at "none" when no effort is sent.
# - gpt-6.1-sol (2026-11-27): rejects "none" and "minimal" with HTTP 400 (supported:
#   low/medium/high/xhigh/max) and defaults to "medium".
# - gpt-5.6-sol (2026-11-27): accepts "none".
# None marks a selectable model whose efforts are not verified yet: no effort is sent.
# A key applies to that exact ID and its dated snapshots (gpt-5.4-2026-03-05) only;
# siblings such as gpt-5.4-mini or gpt-5.4-pro are different models and need their own entry.
FAST_REASONING_EFFORTS: dict[str, ReasoningEffort] = {
    "gpt-5.6-terra": "none",
    "gpt-5.4": "none",
    "gpt-6.1-sol": "low",
    "gpt-5.6-sol": "none",
}
SNAPSHOT_SUFFIX = re.compile(r"-\d{4}-\d{2}-\d{2}")


def fast_reasoning_effort(model: str) -> ReasoningEffort:
    """Return the configured fast effort, or None to leave the API default."""

    name = model.strip().lower()
    for key, effort in FAST_REASONING_EFFORTS.items():
        if name == key or (name.startswith(key) and SNAPSHOT_SUFFIX.fullmatch(name[len(key):])):
            return effort
    return None


def model_settings_for(model: str) -> ModelSettings:
    """Pin known models to their fastest supported effort; never send an unverified one."""

    effort = fast_reasoning_effort(model)
    return ModelSettings(reasoning=Reasoning(effort=effort) if effort else None)


class AgentRunner(Protocol):
    """Injectable contract used by application workflows and unit tests."""

    def run(
        self,
        agent: Agent[None],
        prompt: str,
        output_type: type[StructuredOutput],
        *,
        max_turns: int = 1,
        hooks: RunHooks | None = None,
    ) -> StructuredOutput: ...


class OpenAIAgentRunner:
    """Production runner using the official OpenAI Agents SDK."""

    def __init__(
        self,
        api_key: str,
        *,
        workflow_name: str = "Meeting Insight Agent",
        timeout_seconds: float = 120.0,
    ):
        self._metrics: list[AgentCallMetric] = []
        self._run_config = RunConfig(
            model_provider=OpenAIProvider(api_key=api_key),
            model_settings=ModelSettings(timeout=timeout_seconds),
            workflow_name=workflow_name,
            # The SDK exports traces only with the OPENAI_API_KEY environment variable, not
            # the key passed here. Without it every call logs "skipping trace export", so
            # skip tracing up front. Never set a global export key from a UI key: on a
            # shared deployment it would send one user's traces under another user's key.
            tracing_disabled=not os.environ.get("OPENAI_API_KEY", "").strip(),
            trace_include_sensitive_data=False,
        )

    @property
    def metrics(self) -> list[AgentCallMetric]:
        return list(self._metrics)

    def run(
        self,
        agent: Agent[None],
        prompt: str,
        output_type: type[StructuredOutput],
        *,
        max_turns: int = 1,
        hooks: RunHooks | None = None,
    ) -> StructuredOutput:
        """Single-turn structured output by default; tool-using agents pass a larger ``max_turns``."""

        started = perf_counter()
        result = Runner.run_sync(
            agent,
            prompt,
            max_turns=max_turns,
            hooks=hooks,
            run_config=self._run_config,
        )
        duration_ms = round((perf_counter() - started) * 1000)
        usage = result.context_wrapper.usage
        self._metrics.append(
            AgentCallMetric(
                agent_name=agent.name,
                model=str(agent.model),
                duration_ms=duration_ms,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                total_tokens=usage.total_tokens,
            )
        )
        output = result.final_output
        if isinstance(output, output_type):
            return output
        return cast(StructuredOutput, output_type.model_validate(output))
