"""Build the analyst's session handoff from task-scoped observations."""

from dataclasses import dataclass

from meeting_agent.dev_checklist import CHECKLIST_BY_KEY
from meeting_agent.schemas import PipelineResult, RpaBusinessAnalysisBatch

INTERPRETATION_TOPIC = "원문 해석 확인"


@dataclass(frozen=True)
class Followup:
    key: str
    category: str
    text: str
    reason: str = ""
    quotes: tuple[str, ...] = ()
    topic: str = ""


def task_followups(result: PipelineResult, task_id: str) -> list[Followup]:
    batch = result.report
    if not isinstance(batch, RpaBusinessAnalysisBatch):
        return []
    index = next(i for i, t in enumerate(batch.task_segments) if t.task_id == task_id)
    segment, report = batch.task_segments[index], batch.reports[index]
    rows = []
    for item in result.evidence:
        if item.citation and item.citation.task_id == task_id:
            c = item.citation
            source = result.transcript_source_label(c.quote) if c.source == "transcript" else f"보충 답변 · {c.source}"
            rows.append(Followup("fact:" + c.field, "근거가 있는 내용", item.claim, source, (c.quote,)))
        elif not item.citation and item.group.startswith(task_id + " ·"):
            rows.append(Followup("gap:" + item.label, "근거 확인 필요", item.claim))
    for key, answer in result.answer_sources.items():
        if key.startswith(task_id + "."):
            field, _, origin = key[len(task_id) + 1:].rpartition(".")
            topic = CHECKLIST_BY_KEY[field].label if field in CHECKLIST_BY_KEY else ""
            if origin.startswith("material"):
                rows.append(Followup("answer:" + key, "자료 확인", answer, f"현업 자료 · {topic or field}", topic=topic))
            else:
                round_number = origin.removeprefix("round")
                rows.append(Followup("answer:" + key, "현업 답변", answer, f"{round_number}차 보충 답변 · {field}", topic=topic))
    for index, item in enumerate(result.accepted_changes):
        if item.change.task in {task_id, segment.task_name}:
            rows.append(Followup(f"update:{index}", item.change.kind, item.change.summary,
                                 item.source_label, (item.change.quote,)))
    review = result.task_reviews.get(task_id)
    priority = {q.field for q in result.rpa_review.questions} if result.rpa_review else set()
    if review:
        for q in review.questions:
            field = task_id + "." + q.field
            if any(k.startswith(field + ".round") for k in result.answer_sources):
                continue
            label = "우선 질문" if field in priority and field not in result.deferred_fields else "현업 확인 필요"
            topic = (CHECKLIST_BY_KEY[q.field].label if q.field in CHECKLIST_BY_KEY
                     else INTERPRETATION_TOPIC if q.field.startswith("interpretation_") else "")
            rows.append(Followup("question:" + q.field, label, q.question, q.reason, topic=topic))
        for c in review.conflicts:
            sources = [segment.source_text, *(v for k, v in result.answer_sources.items() if k.startswith(task_id + "."))]
            quotes = tuple(dict.fromkeys(q for q in c.quotes if q.strip() and any(q in s for s in sources)))
            if len(quotes) >= 2:
                rows.append(Followup("conflict:" + c.question, "충돌 확인", c.question, quotes=quotes))
        rows.extend(Followup("request:" + r.description, "요청할 자료", r.description, r.reason) for r in review.material_requests)
    else:
        rows.extend(Followup("question:" + q, "현업 확인 필요", q) for q in report.open_questions)
        if report.input_data:
            rows.append(Followup("request:input", "요청할 자료",
                                 "입력 자료 예시 요청 · " + ", ".join(report.input_data),
                                 "입력 형식과 필수 열을 확인하기 위한 제안"))
    return rows
