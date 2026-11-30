"""Structured report, RPA analysis, review, and revision Agent definitions."""

from agents import Agent, AgentOutputSchema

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
    CitedReport,
    MeetingReport,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
    RpaReviewDecision,
    RpaTaskBatch,
)


def _agent(name: str, instructions: str, model: str, output_type: type) -> Agent[None]:
    if output_type in (MeetingReport, RpaBusinessAnalysisReport, RpaBusinessAnalysisBatch):
        output_type = CitedReport[output_type]
        instructions += """
보고서와 citations 목록을 함께 반환한다. 확정되지 않은 제안을 결정으로 쓰지 않는다.
담당자와 기한은 각각 명시된 경우만 기록하고 나머지는 미정으로 둔다. 상대 기한을 보존한다.
각 citation에 task_id(일반 회의록은 빈 문자열, RPA는 제공된 과제 ID),
field, claim(최종 필드값 그대로), source, quote(해당 주장을 뒷받침하는 짧은 원문 그대로)를 쓴다.
떨어져 있는 원문 구절 여러 개가 필요하면 quote에 구절마다 줄을 바꿔 각각 원문 그대로 쓴다.
인용 대상 field는 다음뿐이다. 이 목록의 항목은 하나도 빠짐없이 인용하고, 목록 밖 field(title, purpose,
systems 등)는 인용하지 않는다.
- 일반 회의록: decisions.N, action_items.N.task, action_items.N.owner, action_items.N.due_date
- RPA: process_steps.N.action, business_rules.N, exceptions.N,
  dev_checklist.<key>(status가 확인됨 또는 일부 확인인 항목, claim은 detail 그대로)
번호는 1부터 시작하며 process_steps만 단계의 order 값을 쓴다. 미정인 값은 인용하지 않는다.
source는 원문(<transcript>, <task_transcript> 블록 모두)이면 transcript, 보충 답변이면 그 답변의 고유 키다.
다른 과제나 다른 답변을 인용하지 않는다. 공통 맥락은 인용할 수 없다.
수정 시에도 최종 보고서에 맞는 전체 citations를 다시 반환한다."""
    schema = AgentOutputSchema(output_type)
    # Keep runtime Pydantic defaults out of the strict Responses API contract.
    document = schema.json_schema()
    for definition in (document, *document.get("$defs", {}).values()):
        for field in definition.get("properties", {}).values():
            field.pop("default", None)
    return Agent(
        name=name,
        instructions=instructions,
        model=model,
        model_settings=model_settings_for(model),
        output_type=schema,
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
