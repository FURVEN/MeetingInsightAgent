"""Meeting classifier Agent definition."""

from agents import Agent

from meeting_agent.agents.runtime import model_settings_for
from meeting_agent.prompts import CLASSIFICATION_SYSTEM_PROMPT
from meeting_agent.schemas import MeetingClassification


def create_classifier_agent(model: str) -> Agent[None]:
    """Create the specialist that determines the meeting's dominant purpose."""

    return Agent(
        name="Meeting Classifier",
        instructions=CLASSIFICATION_SYSTEM_PROMPT,
        model=model,
        model_settings=model_settings_for(model),
        output_type=MeetingClassification,
    )
