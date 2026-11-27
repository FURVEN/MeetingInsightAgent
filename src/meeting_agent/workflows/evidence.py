"""Match final report fields to excerpts in their original task or answer."""

from collections import defaultdict
from collections.abc import Iterator

from meeting_agent.schemas import (
    EvidenceItem, GeneratedReport, MeetingReport, RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport, WorkflowState,
)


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


def normalized(text: str) -> str:
    return " ".join(text.split())


def check_evidence(state: WorkflowState, report: GeneratedReport) -> tuple[list[EvidenceItem], list[str]]:
    transcript = normalized(state.get("transcript", ""))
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
            (s.task_id, f"{s.task_id} · {s.task_name}", [normalized(q) for q in (s.source_excerpts or [s.source_text])], r)
            for s, r in zip(segments, report.reports)
        ]

    items = []
    for task_id, group, excerpts, task_report in groups:
        for field, label, claim in target_fields(task_report):
            candidates = by_field.pop((task_id, field), [])
            match = None
            for citation in candidates:
                quote = normalized(citation.quote)
                if citation.source == "transcript":
                    found = quote in transcript and any(quote in excerpt for excerpt in excerpts)
                else:
                    answer = state.get("answer_sources", {}).get(citation.source, "")
                    same_task = citation.source.startswith(task_id + ".") if task_id else isinstance(task_report, RpaBusinessAnalysisReport)
                    found = same_task and quote in normalized(answer)
                if quote and found and normalized(citation.claim) == normalized(claim):
                    match = citation
                    break
            display_group = label.split(" · ")[0] if isinstance(task_report, MeetingReport) else group
            items.append(EvidenceItem(group=display_group, label=label, claim=claim, citation=match))
            if not match:
                errors.append(f"{group} {field} ({claim}): 근거 확인 필요")
    errors.extend(f"잘못된 근거 참조: {task} {field}" for task, field in by_field)
    return items, errors
