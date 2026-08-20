"""Structured report, RPA analysis, review, and revision Agent definitions."""

from agents import Agent

from meeting_agent.agents.runtime import model_settings_for
from meeting_agent.prompts import (
    REPORT_SYSTEM_PROMPT,
    REVISION_SYSTEM_PROMPT,
    RPA_ANALYSIS_SYSTEM_PROMPT,
    RPA_ENRICH_SYSTEM_PROMPT,
    RPA_REVIEW_SYSTEM_PROMPT,
    RPA_TASK_SEGMENTATION_SYSTEM_PROMPT,
)
from meeting_agent.schemas import (
    MeetingReport,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
    RpaReviewDecision,
    RpaTaskBatch,
)


def _agent(name: str, instructions: str, model: str, output_type: type) -> Agent[None]:
    return Agent(
        name=name,
        instructions=instructions,
        model=model,
        model_settings=model_settings_for(model),
        output_type=output_type,
    )


def create_meeting_writer_agent(model: str) -> Agent[None]:
    return _agent("Meeting Report Writer", REPORT_SYSTEM_PROMPT, model, MeetingReport)


def create_rpa_segmenter_agent(model: str) -> Agent[None]:
    return _agent(
        "RPA Task Segmenter",
        RPA_TASK_SEGMENTATION_SYSTEM_PROMPT,
        model,
        RpaTaskBatch,
    )


def create_rpa_analyst_agent(model: str) -> Agent[None]:
    return _agent(
        "RPA Business Analyst",
        RPA_ANALYSIS_SYSTEM_PROMPT,
        model,
        RpaBusinessAnalysisReport,
    )


def create_rpa_reviewer_agent(model: str) -> Agent[None]:
    return _agent(
        "RPA Completeness Reviewer",
        RPA_REVIEW_SYSTEM_PROMPT,
        model,
        RpaReviewDecision,
    )


def create_rpa_enricher_agent(model: str) -> Agent[None]:
    return _agent(
        "RPA Answer Enricher",
        RPA_ENRICH_SYSTEM_PROMPT,
        model,
        RpaBusinessAnalysisReport,
    )


def create_report_reviser_agent(
    model: str,
    output_type: type[MeetingReport]
    | type[RpaBusinessAnalysisReport]
    | type[RpaBusinessAnalysisBatch],
) -> Agent[None]:
    return _agent(
        "Report Validation Reviser", REVISION_SYSTEM_PROMPT, model, output_type
    )
