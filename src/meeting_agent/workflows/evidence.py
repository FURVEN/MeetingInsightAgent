"""Match final report fields to excerpts in their original task or answer."""

import re
from collections import defaultdict
from collections.abc import Iterator

from meeting_agent.dev_checklist import CHECKLIST_BY_KEY
from meeting_agent.text_match import locate_all as locate
from meeting_agent.schemas import (
    EvidenceItem, GeneratedReport, MeetingReport, RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport, WorkflowState,
)


# Field shapes that target_fields can produce. A leftover citation of this shape points at
# a claim the report no longer has; a citation of any other field (title, purpose, ...) is
# only an extra the model added and is ignored rather than failing validation.
MEETING_TARGET = re.compile(r"(decisions\.\d+|action_items\.\d+\.(task|owner|due_date))")
RPA_TARGET = re.compile(r"(process_steps\.\d+\.action|business_rules\.\d+|exceptions\.\d+|dev_checklist\.\w+)")


def target_fields(report: MeetingReport | RpaBusinessAnalysisReport) -> Iterator[tuple[str, str, str]]:
    if isinstance(report, MeetingReport):
        for i, value in enumerate(report.decisions, 1):
            yield f"decisions.{i}", f"결정사항 {i}", value
        for i, item in enumerate(report.action_items, 1):
            for field, label in (("task", "할 일"), ("owner", "담당자"), ("due_date", "기한")):
                value = getattr(item, field)
                if value != "미정":
                    yield f"action_items.{i}.{field}", f"후속 조치 {i} · {label}", value
    else:
        for step in report.process_steps:
            yield f"process_steps.{step.order}.action", f"업무 단계 {step.order}", step.action
        for field, label in (("business_rules", "업무 규칙"), ("exceptions", "예외")):
            for i, value in enumerate(getattr(report, field), 1):
                yield f"{field}.{i}", f"{label} {i}", value
        for item in report.dev_checklist:
            if item.status in ("확인됨", "일부 확인") and item.detail:
                yield f"dev_checklist.{item.key}", f"체크리스트 · {CHECKLIST_BY_KEY[item.key].label}", item.detail


def normalized(text: str) -> str:
    return " ".join(text.split())


def check_evidence(state: WorkflowState, report: GeneratedReport) -> tuple[list[EvidenceItem], list[str]]:
    transcript = state.get("transcript", "")
    by_field = defaultdict(list)
    for citation in state.get("citations", []):
        by_field[citation.task_id, citation.field].append(citation)
    title = "일반 회의록" if isinstance(report, MeetingReport) else "RPA 업무분석서"
    groups = [("", title, [transcript], report)]
    errors = []
    if isinstance(report, RpaBusinessAnalysisBatch):
        original = state.get("rpa_task_batch")
        segments = original.tasks if original else report.task_segments
        if report.task_segments != segments or len(report.reports) != len(segments):
            errors.append("분석서의 과제 구분이 원래 과제 목록과 다릅니다.")
        groups = [
            (s.task_id, f"{s.task_id} · {s.task_name}", s.source_excerpts or [s.source_text], r)
            for s, r in zip(segments, report.reports)
        ]

    answers = state.get("answer_sources", {})
    items = []
    for task_id, group, excerpts, task_report in groups:
        for field, label, claim in target_fields(task_report):
            candidates = by_field.pop((task_id, field), [])
            match = None
            for citation in candidates:
                if citation.source in answers:
                    same_task = citation.source.startswith(task_id + ".") if task_id else isinstance(task_report, RpaBusinessAnalysisReport)
                    span = locate(citation.quote, answers[citation.source])
                    found = same_task and bool(span)
                    source = citation.source
                else:
                    # Any other source names the transcript: models often write the input tag
                    # (task_transcript) instead. The quote itself decides whether it is grounded.
                    span = locate(citation.quote, transcript)
                    # Passages of one claim may sit in different excerpts of the same task.
                    found = bool(span) and bool(locate(citation.quote, "\n".join(excerpts)))
                    source = "transcript"
                if found and normalized(citation.claim) == normalized(claim):
                    # Show the analyst the source exactly as written, not the model's tidied copy.
                    match = citation.model_copy(update={"quote": span, "source": source})
                    break
            # Meeting evidence is grouped by section (결정사항, 후속 조치), not one box per item.
            display_group = re.sub(r"\s*\d+$", "", label.split(" · ")[0]) if isinstance(task_report, MeetingReport) else group
            items.append(EvidenceItem(group=display_group, label=label, claim=claim, citation=match))
            if not match:
                errors.append(f"{group} {field} ({claim}): 근거 확인 필요")
    known_tasks = {task_id for task_id, *_ in groups}
    shape = MEETING_TARGET if isinstance(report, MeetingReport) else RPA_TARGET
    errors.extend(
        f"잘못된 근거 참조: {task} {field}"
        for task, field in by_field
        if task not in known_tasks or shape.fullmatch(field)
    )
    return items, errors
