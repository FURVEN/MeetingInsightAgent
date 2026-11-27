"""Stable Markdown rendering for meeting reports."""

from __future__ import annotations

from meeting_agent.dev_checklist import CHECKLIST_BY_KEY, DEV_CHECKLIST, DONE_STATUSES, OPEN_STATUSES
from meeting_agent.schemas import (
    GeneratedReport,
    MeetingReport,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
)


EMPTY_VALUE = "해당 사항 없음"


def _bullet_list(values: list[str]) -> str:
    cleaned = [value.strip() for value in values if value.strip()]
    if not cleaned:
        return f"- {EMPTY_VALUE}"
    return "\n".join(f"- {value}" for value in cleaned)


def _escape_table_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>")


def _action_items_table(report: GeneratedReport) -> str:
    header = "| 할 일 | 담당자 | 기한 | 상태 |\n|---|---|---|---|"
    if not report.action_items:
        return f"{header}\n| {EMPTY_VALUE} | - | - | - |"

    rows = []
    for item in report.action_items:
        rows.append(
            "| {task} | {owner} | {due_date} | {status} |".format(
                task=_escape_table_cell(item.task),
                owner=_escape_table_cell(item.owner),
                due_date=_escape_table_cell(item.due_date),
                status=_escape_table_cell(item.status),
            )
        )
    return f"{header}\n" + "\n".join(rows)


def _keywords(values: list[str]) -> str:
    cleaned = [value.strip().replace("`", "") for value in values if value.strip()]
    if not cleaned:
        return EMPTY_VALUE
    return " ".join(f"`{value}`" for value in cleaned)


def _render_meeting_report(report: MeetingReport) -> str:
    return f"""# {report.title}

> {report.one_line_summary}

## 회의 개요

{report.overview}

## 주요 안건

{_bullet_list(report.agendas)}

## 결정사항

{_bullet_list(report.decisions)}

## Action Items

{_action_items_table(report)}

## 리스크

{_bullet_list(report.risks)}

## 미해결 질문

{_bullet_list(report.open_questions)}

## 키워드

{_keywords(report.keywords)}
"""


# RPA lists are empty when the interview never mentioned them, which is not the same as
# "none exist". Saying so keeps an analyst from reading a gap as a confirmed answer.
NOT_STATED = "_인터뷰에서 확인되지 않음_"
UNKNOWN_VALUES = {"", "미정", "모름", "확인 필요", "알 수 없음"}
STATUS_MARKS = {"확인됨": "확인됨", "해당 없음": "해당 없음", "일부 확인": "**일부 확인**", "미확인": "**미확인**"}


def _is_unknown(value: str) -> bool:
    return value.strip() in UNKNOWN_VALUES


def _cleaned(values: list[str]) -> list[str]:
    return [value.strip() for value in values if value.strip()]


def _rpa_bullets(values: list[str]) -> str:
    cleaned = _cleaned(values)
    return "\n".join(f"- {value}" for value in cleaned) if cleaned else NOT_STATED


def _rpa_numbered(values: list[str]) -> str:
    # Numbers match the evidence labels ("업무 규칙 2") shown beside the report.
    cleaned = _cleaned(values)
    if not cleaned:
        return NOT_STATED
    return "\n".join(f"{index}. {value}" for index, value in enumerate(cleaned, 1))


def _inline(values: list[str]) -> str:
    return _escape_table_cell(", ".join(_cleaned(values))) or "미정"


def rpa_readiness(report: RpaBusinessAnalysisReport) -> str:
    """Checklist items settled before development, e.g. "4/11"; "-" before the checklist existed."""

    if not report.dev_checklist:
        return "-"
    done = sum(item.status in DONE_STATUSES for item in report.dev_checklist)
    return f"{done}/{len(DEV_CHECKLIST)}"


def rpa_unconfirmed_items(report: RpaBusinessAnalysisReport) -> list[str]:
    """Labels a developer still needs answered before building the bot."""

    missing = [
        CHECKLIST_BY_KEY[item.key].label
        for item in report.dev_checklist
        if item.status in OPEN_STATUSES
    ]
    if _is_unknown(report.process_owner):
        missing.append("업무 담당자")
    return missing


def _uncertain_readings(report: RpaBusinessAnalysisReport) -> list:
    return [item for item in report.interpretations if item.confidence == "낮음"]


def rpa_followup_count(report: RpaBusinessAnalysisReport) -> int:
    return (
        len(rpa_unconfirmed_items(report))
        + len(_cleaned(report.open_questions))
        + len(_uncertain_readings(report))
    )


def _interpretation_notes(report: RpaBusinessAnalysisReport) -> str:
    lines = ["_전사문의 오인식·구어·지시 표현을 문맥으로 해석한 내용입니다. 확신이 낮은 해석은 현업 확인 질문에 포함됩니다._", ""]
    for item in report.interpretations:
        check = " (확인 필요)" if item.confidence == "낮음" else ""
        lines.append(f"- ‘{item.original}’ → **{item.interpreted}** · {item.kind} · 확신 {item.confidence}{check}")
        if item.basis:
            lines.append(f"  - 근거: {item.basis}")
    return "\n".join(lines)


def _checklist_list(report: RpaBusinessAnalysisReport) -> str:
    # A nested list rather than a table: long Korean answers squeeze table columns until
    # the label and status wrap one syllable per line in Streamlit and Notion.
    if not report.dev_checklist:
        return "_개발 착수 체크리스트를 도입하기 전의 분석입니다. 답변을 반영하거나 다시 분석하면 생성됩니다._"
    lines = []
    for item in report.dev_checklist:
        lines.append(f"- **{CHECKLIST_BY_KEY[item.key].label}** · {STATUS_MARKS[item.status]}")
        if item.detail:
            lines.append(f"  - 확인된 내용: {item.detail}")
        if item.missing:
            lines.append(f"  - 추가 확인: {item.missing}")
    return "\n".join(lines)


def _process_steps_table(report: RpaBusinessAnalysisReport) -> str:
    if not report.process_steps:
        return NOT_STATED
    rows = ["| # | 담당 | 업무 내용 | 시스템 | 입력 → 출력 |", "|---:|---|---|---|---|"]
    for step in report.process_steps:
        if _is_unknown(step.input_data) and _is_unknown(step.output_data):
            flow = "미정"
        else:
            flow = f"{step.input_data} → {step.output_data}"
        cells = (step.actor, step.action, step.system, flow)
        rows.append(f"| {step.order} | " + " | ".join(_escape_table_cell(c) for c in cells) + " |")
    return "\n".join(rows)


def _labeled(label: str, body: str) -> str:
    return f"**{label}**\n\n{body}"


def _labeled_lists(pairs: tuple[tuple[str, list[str]], ...]) -> str:
    return "\n\n".join(_labeled(label, _rpa_bullets(values)) for label, values in pairs)


def render_rpa_task_section(
    report: RpaBusinessAnalysisReport,
    *,
    level: int = 1,
    heading: str | None = None,
) -> str:
    """Render one task. ``heading=None`` uses the report title; ``heading=""`` omits it.

    Development information comes first; adoption-review items close the task as an appendix.
    """

    top, sub = "#" * level, "#" * (level + 1)
    parts = []
    if heading != "":
        parts.append(f"{top} {heading or report.title}")
    parts.append(
        "| 개발 준비도 | 수행 주기 | 월 처리량 | 건당 처리시간 |\n|:---:|:---:|:---:|:---:|\n"
        f"| **{rpa_readiness(report)}** | {_escape_table_cell(report.frequency)} | "
        f"{_escape_table_cell(report.monthly_volume)} | {_escape_table_cell(report.average_handling_time)} |"
    )
    parts.append(f"> {report.purpose}")

    unconfirmed = rpa_unconfirmed_items(report)
    questions = _cleaned(report.open_questions)
    uncertain = _uncertain_readings(report)
    if unconfirmed or questions or uncertain:
        todo = [f"{sub} 확인 필요 사항"]
        if unconfirmed:
            todo.append("**개발 전 확인** " + " · ".join(unconfirmed))
        if uncertain:
            todo.append(f"**원문 해석 확인** {len(uncertain)}건 (아래 원문 해석 메모)")
        if questions:
            todo.append(_rpa_numbered(questions))
        parts.append("\n\n".join(todo))
    if report.interpretations:
        parts.append(f"{sub} 원문 해석 메모\n\n{_interpretation_notes(report)}")

    parts.append(f"{sub} 1. 개발 착수 체크리스트\n\n{_checklist_list(report)}")
    parts.append(
        f"{sub} 2. 업무 개요\n\n| 항목 | 내용 |\n|---|---|\n"
        f"| 업무명 | {_escape_table_cell(report.process_name)} |\n"
        f"| 담당 부서 | {_escape_table_cell(report.department)} |\n"
        f"| 업무 담당자 | {_escape_table_cell(report.process_owner)} |\n"
        f"| 업무 발생 조건 | {_escape_table_cell(report.trigger)} |\n"
        f"| 사용 시스템 | {_inline(report.systems)} |\n"
        f"| 입력 데이터 | {_inline(report.input_data)} |\n"
        f"| 출력 데이터 | {_inline(report.output_data)} |"
    )
    parts.append(
        f"{sub} 3. 현행 업무(AS-IS)\n\n{report.current_process_summary}\n\n{_process_steps_table(report)}"
    )
    parts.append(
        f"{sub} 4. 업무 규칙과 예외\n\n"
        + _labeled("업무 규칙", _rpa_numbered(report.business_rules))
        + "\n\n"
        + _labeled("예외사항", _rpa_numbered(report.exceptions))
    )
    parts.append(
        f"{sub} 5. 자동화 범위\n\n"
        + _labeled_lists((("자동화 대상", report.automation_scope), ("자동화 제외", report.out_of_scope)))
    )
    parts.append(
        f"{sub} 6. 보안·선행조건\n\n"
        + _labeled_lists(
            (("보안·개인정보·권한", report.security_considerations), ("선행조건", report.dependencies))
        )
    )
    actions = _action_items_table(report) if report.action_items else NOT_STATED
    parts.append(f"{sub} 7. 후속조치\n\n{actions}")
    parts.append(
        f"{sub} 부록. 도입 검토\n\n"
        + _labeled("자동화 가능성", f"**{report.automation_feasibility}**")
        + "\n\n"
        + _labeled_lists(
            (
                ("현행 문제점", report.pain_points),
                ("기대효과", report.expected_benefits),
                ("리스크", report.risks),
            )
        )
    )
    return "\n\n".join(parts) + "\n"


def _render_rpa_analysis(report: RpaBusinessAnalysisReport) -> str:
    return render_rpa_task_section(report)


def rpa_overview_rows(batch: RpaBusinessAnalysisBatch) -> list[dict[str, object]]:
    """One comparable row per task, shared by the Markdown summary and the UI table."""

    return [
        {
            "ID": segment.task_id,
            "과제명": segment.task_name,
            "개발 준비도": rpa_readiness(report),
            "확인 필요": rpa_followup_count(report),
            "수행 주기": report.frequency,
            "월 처리량": report.monthly_volume,
            "건당 처리시간": report.average_handling_time,
            "자동화 가능성": report.automation_feasibility,
        }
        for segment, report in zip(batch.task_segments, batch.reports, strict=True)
    ]


def _render_rpa_batch(batch: RpaBusinessAnalysisBatch) -> str:
    rows = rpa_overview_rows(batch)
    columns = list(rows[0])
    table = "\n".join(
        [
            "| " + " | ".join(columns) + " |",
            "|---|---|:---:|---:|---|---|---|:---:|",
            *(
                "| " + " | ".join(_escape_table_cell(str(row[c])) for c in columns) + " |"
                for row in rows
            ),
        ]
    )
    pending = sum(int(row["확인 필요"]) for row in rows)
    sections = "\n\n---\n\n".join(
        render_rpa_task_section(report, level=2, heading=f"{segment.task_id} · {segment.task_name}").strip()
        for segment, report in zip(batch.task_segments, batch.reports, strict=True)
    )
    return f"""# {batch.title}

> RPA 과제 **{len(rows)}개** · 개발 전 확인 필요 **{pending}건**

## 과제 요약

{table}

## 공통 맥락

{_rpa_bullets(batch.shared_context)}

---

{sections}
"""


def render_report_markdown(report: GeneratedReport) -> str:
    """Render the selected report type with a deterministic section order."""

    if isinstance(report, RpaBusinessAnalysisBatch):
        return _render_rpa_batch(report)
    if isinstance(report, RpaBusinessAnalysisReport):
        return _render_rpa_analysis(report)
    return _render_meeting_report(report)
