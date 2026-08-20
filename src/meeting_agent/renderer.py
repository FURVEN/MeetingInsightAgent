"""Stable Markdown rendering for meeting reports."""

from __future__ import annotations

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


def _process_steps_table(report: RpaBusinessAnalysisReport) -> str:
    header = (
        "| 순서 | 담당 역할 | 업무 내용 | 사용 시스템 | 입력 | 출력 |\n"
        "|---:|---|---|---|---|---|"
    )
    if not report.process_steps:
        return f"{header}\n| - | {EMPTY_VALUE} | - | - | - | - |"
    rows = []
    for step in report.process_steps:
        rows.append(
            "| {order} | {actor} | {action} | {system} | {input_data} | {output_data} |".format(
                order=step.order,
                actor=_escape_table_cell(step.actor),
                action=_escape_table_cell(step.action),
                system=_escape_table_cell(step.system),
                input_data=_escape_table_cell(step.input_data),
                output_data=_escape_table_cell(step.output_data),
            )
        )
    return f"{header}\n" + "\n".join(rows)


def _render_rpa_analysis(report: RpaBusinessAnalysisReport) -> str:
    return f"""# {report.title}

> RPA 업무분석 결과 · 자동화 가능성: **{report.automation_feasibility}**

## 1. 업무 기본정보

| 항목 | 내용 |
|---|---|
| 업무명 | {_escape_table_cell(report.process_name)} |
| 담당 부서 | {_escape_table_cell(report.department)} |
| 업무 담당자 | {_escape_table_cell(report.process_owner)} |
| 업무 발생 조건 | {_escape_table_cell(report.trigger)} |
| 수행 주기 | {_escape_table_cell(report.frequency)} |
| 월 처리량 | {_escape_table_cell(report.monthly_volume)} |
| 건당 평균 처리시간 | {_escape_table_cell(report.average_handling_time)} |

## 2. 업무 목적

{report.purpose}

## 3. 현행 업무(AS-IS) 요약

{report.current_process_summary}

## 4. 현행 프로세스 단계

{_process_steps_table(report)}

## 5. 사용 시스템

{_bullet_list(report.systems)}

## 6. 입출력 데이터

### 입력 데이터

{_bullet_list(report.input_data)}

### 출력 데이터

{_bullet_list(report.output_data)}

## 7. 업무 규칙 및 예외

### 업무 규칙

{_bullet_list(report.business_rules)}

### 예외사항

{_bullet_list(report.exceptions)}

## 8. 현행 문제점

{_bullet_list(report.pain_points)}

## 9. 자동화 검토

### 자동화 대상 범위

{_bullet_list(report.automation_scope)}

### 자동화 제외 범위

{_bullet_list(report.out_of_scope)}

### 자동화 가능성

**{report.automation_feasibility}**

## 10. 기대효과

{_bullet_list(report.expected_benefits)}

## 11. 리스크 및 보안 고려사항

### 리스크

{_bullet_list(report.risks)}

### 보안·개인정보·권한

{_bullet_list(report.security_considerations)}

## 12. 선행조건 및 추가 확인사항

### 선행조건

{_bullet_list(report.dependencies)}

### 추가 확인사항

{_bullet_list(report.open_questions)}

## 13. 후속조치

{_action_items_table(report)}
"""


def _demote_rpa_headings(
    markdown: str,
    order: int,
    task_id: str,
    task_name: str,
) -> str:
    lines: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("# "):
            lines.append(f"## {order}. [{task_id}] {task_name}")
        elif line.startswith("### "):
            lines.append(f"#### {line[4:]}")
        elif line.startswith("## "):
            lines.append(f"### {line[3:]}")
        else:
            lines.append(line)
    return "\n".join(lines).strip()


def _render_rpa_batch(batch: RpaBusinessAnalysisBatch) -> str:
    task_rows = [
        f"| {segment.order} | {segment.task_id} | {_escape_table_cell(segment.task_name)} | "
        f"{report.automation_feasibility} |"
        for segment, report in zip(batch.task_segments, batch.reports, strict=True)
    ]
    task_table = (
        "| 순서 | 과제 ID | 과제명 | 자동화 가능성 |\n|---:|---|---|---|\n"
        + "\n".join(task_rows)
    )
    sections = [
        _demote_rpa_headings(
            _render_rpa_analysis(report),
            segment.order,
            segment.task_id,
            segment.task_name,
        )
        for segment, report in zip(batch.task_segments, batch.reports, strict=True)
    ]
    joined_sections = "\n\n---\n\n".join(sections)
    return f"""# {batch.title}

> 하나의 입력에서 **{len(batch.reports)}개 RPA 과제**를 분리하여 분석했습니다.

## 과제 목록

{task_table}

## 공통 맥락

{_bullet_list(batch.shared_context)}

---

{joined_sections}
"""


def render_report_markdown(report: GeneratedReport) -> str:
    """Render the selected report type with a deterministic section order."""

    if isinstance(report, RpaBusinessAnalysisBatch):
        return _render_rpa_batch(report)
    if isinstance(report, RpaBusinessAnalysisReport):
        return _render_rpa_analysis(report)
    return _render_meeting_report(report)
