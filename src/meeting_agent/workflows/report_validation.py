"""Deterministic business validation for generated reports."""

from __future__ import annotations

from meeting_agent.dev_checklist import DEV_CHECKLIST_KEYS
from meeting_agent.text_match import locate
from meeting_agent.workflows.evidence import check_evidence
from meeting_agent.schemas import (
    ActionItem,
    normalize_action_status,
    DevChecklistItem,
    TranscriptInterpretation,
    WorkflowState,
    MeetingReport,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
    RpaProcessStep,
)


LIST_FIELDS = {
    "agendas": "주요 안건",
    "decisions": "결정사항",
    "risks": "리스크",
    "open_questions": "미해결 질문",
    "keywords": "키워드",
}

RPA_LIST_FIELDS = {
    "systems": "사용 시스템",
    "input_data": "입력 데이터",
    "output_data": "출력 데이터",
    "business_rules": "업무 규칙",
    "exceptions": "예외사항",
    "pain_points": "문제점",
    "automation_scope": "자동화 범위",
    "out_of_scope": "자동화 제외 범위",
    "expected_benefits": "기대효과",
    "risks": "리스크",
    "security_considerations": "보안 고려사항",
    "dependencies": "선행조건",
    "open_questions": "추가 확인사항",
}


def _normalize_action_item(item: ActionItem) -> ActionItem:
    return item.model_copy(
        update={
            "task": item.task.strip(),
            "owner": item.owner.strip() or "미정",
            "due_date": item.due_date.strip() or "미정",
            "status": normalize_action_status(item.status),
        }
    )


def _validate_meeting_report(
    state: WorkflowState, report: MeetingReport
) -> tuple[MeetingReport, list[str]]:
    errors: list[str] = []

    for field_name, label in (
        ("title", "제목"),
        ("one_line_summary", "한 줄 요약"),
        ("overview", "회의 개요"),
    ):
        if not getattr(report, field_name, "").strip():
            errors.append(f"{label}이 비어 있습니다.")

    updates: dict[str, object] = {}
    for field_name, label in LIST_FIELDS.items():
        values = getattr(report, field_name)
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            errors.append(f"{label}에 빈 항목이 있습니다.")
        updates[field_name] = cleaned

    normalized_items = []
    for index, item in enumerate(report.action_items, start=1):
        normalized = _normalize_action_item(item)
        if not normalized.task:
            errors.append(f"Action Item {index}의 할 일이 비어 있습니다.")
        normalized_items.append(normalized)
    updates["action_items"] = normalized_items

    classification = state.get("classification")
    if classification and report.meeting_type != classification.meeting_type:
        errors.append("분류 결과와 회의록의 회의 유형이 다릅니다.")

    normalized_report = report.model_copy(update=updates)
    return normalized_report, errors


def _normalize_process_step(step: RpaProcessStep) -> RpaProcessStep:
    return step.model_copy(
        update={
            "actor": step.actor.strip() or "미정",
            "action": step.action.strip(),
            "system": step.system.strip() or "미정",
            "input_data": step.input_data.strip() or "미정",
            "output_data": step.output_data.strip() or "미정",
        }
    )


def normalize_dev_checklist(items: list[DevChecklistItem]) -> list[DevChecklistItem]:
    """One item per checklist key in canonical order; gaps become 미확인.

    Normalizing instead of raising validation errors keeps a model slip here from
    triggering another revision round.
    """

    by_key: dict[str, DevChecklistItem] = {}
    for item in items:
        by_key.setdefault(item.key, item)
    normalized = []
    for key in DEV_CHECKLIST_KEYS:
        item = by_key.get(key) or DevChecklistItem(key=key, status="미확인", detail="", missing="")
        if item.status in ("확인됨", "일부 확인") and not item.detail:
            item = item.model_copy(update={"status": "미확인"})
        normalized.append(item)
    return normalized


def ground_interpretations(
    items: list[TranscriptInterpretation], sources: list[str]
) -> list[TranscriptInterpretation]:
    """Keep interpretations whose original phrase is in the task's own source text.

    The original is replaced by the source span as written, and duplicates are dropped.
    """

    grounded: dict[str, TranscriptInterpretation] = {}
    for item in items:
        if not item.interpreted:
            continue
        span = next((found for source in sources if (found := locate(item.original, source))), None)
        if span and span not in grounded:
            grounded[span] = item.model_copy(update={"original": span})
    return list(grounded.values())


def _validate_rpa_report(
    report: RpaBusinessAnalysisReport,
) -> tuple[RpaBusinessAnalysisReport, list[str]]:
    errors: list[str] = []
    for field_name, label in (
        ("title", "제목"),
        ("process_name", "업무명"),
        ("purpose", "업무 목적"),
        ("current_process_summary", "현행 업무 요약"),
    ):
        if not getattr(report, field_name, "").strip():
            errors.append(f"{label}이 비어 있습니다.")

    updates: dict[str, object] = {}
    for field_name, label in RPA_LIST_FIELDS.items():
        values = getattr(report, field_name)
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            errors.append(f"{label}에 빈 항목이 있습니다.")
        updates[field_name] = cleaned

    normalized_steps: list[RpaProcessStep] = []
    seen_orders: set[int] = set()
    for index, step in enumerate(report.process_steps, start=1):
        normalized = _normalize_process_step(step)
        if not normalized.action:
            errors.append(f"프로세스 단계 {index}의 업무 내용이 비어 있습니다.")
        if normalized.order in seen_orders:
            errors.append(f"프로세스 단계 순서 {normalized.order}가 중복되었습니다.")
        seen_orders.add(normalized.order)
        normalized_steps.append(normalized)
    updates["process_steps"] = sorted(normalized_steps, key=lambda item: item.order)

    normalized_items = []
    for index, item in enumerate(report.action_items, start=1):
        normalized = _normalize_action_item(item)
        if not normalized.task:
            errors.append(f"후속조치 {index}의 할 일이 비어 있습니다.")
        normalized_items.append(normalized)
    updates["action_items"] = normalized_items
    updates["dev_checklist"] = normalize_dev_checklist(report.dev_checklist)

    return report.model_copy(update=updates), errors


def _answers_for(state: WorkflowState, task_id: str) -> list[str]:
    return [v for k, v in state.get("answer_sources", {}).items() if k.startswith(task_id + ".")]


def validate_report(state: WorkflowState) -> dict:
    report = state["report"]
    if isinstance(report, RpaBusinessAnalysisBatch):
        normalized_reports: list[RpaBusinessAnalysisReport] = []
        errors: list[str] = []
        for segment, task_report in zip(
            report.task_segments, report.reports, strict=True
        ):
            normalized, task_errors = _validate_rpa_report(task_report)
            sources = [*(segment.source_excerpts or [segment.source_text]), *_answers_for(state, segment.task_id)]
            normalized = normalized.model_copy(
                update={"interpretations": ground_interpretations(normalized.interpretations, sources)}
            )
            normalized_reports.append(normalized)
            errors.extend(
                f"[{segment.task_id} {segment.task_name}] {error}"
                for error in task_errors
            )
        normalized_report = report.model_copy(update={"reports": normalized_reports})
    elif isinstance(report, RpaBusinessAnalysisReport):
        normalized_report, errors = _validate_rpa_report(report)
        sources = [state.get("transcript", ""), *state.get("answer_sources", {}).values()]
        normalized_report = normalized_report.model_copy(
            update={"interpretations": ground_interpretations(normalized_report.interpretations, sources)}
        )
    else:
        normalized_report, errors = _validate_meeting_report(state, report)

    evidence, evidence_errors = check_evidence(state, normalized_report)
    return {
        "evidence": evidence,
        "evidence_errors": evidence_errors,
        "report": normalized_report,
        "validation_errors": errors + evidence_errors,
        "current_step": "report_validated",
    }
