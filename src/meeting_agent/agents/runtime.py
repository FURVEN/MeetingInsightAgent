"""Single execution boundary around the OpenAI Agents SDK Runner."""

from __future__ import annotations

from time import perf_counter
from typing import Protocol, TypeVar, cast

from agents import Agent, ModelSettings, RunConfig, Runner
from agents.models.openai_provider import OpenAIProvider
from openai.types.shared.reasoning import Reasoning
from pydantic import BaseModel

from meeting_agent.schemas import AgentCallMetric


StructuredOutput = TypeVar("StructuredOutput", bound=BaseModel)


def model_settings_for(model: str) -> ModelSettings:
    """Keep GPT-5.6 on the fast non-reasoning PoC baseline."""

    reasoning = (
        Reasoning(effort="none") if model.lower().startswith("gpt-5.6") else None
    )
    return ModelSettings(reasoning=reasoning)


class AgentRunner(Protocol):
    """Injectable contract used by application workflows and unit tests."""

    def run(
        self,
        agent: Agent[None],
        prompt: str,
        output_type: type[StructuredOutput],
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
    ) -> StructuredOutput:
        started = perf_counter()
        result = Runner.run_sync(
            agent,
            prompt,
            max_turns=1,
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
