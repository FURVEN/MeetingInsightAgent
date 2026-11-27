from __future__ import annotations

from meeting_agent.renderer import render_report_markdown
from meeting_agent.schemas import (
    ActionItem,
    MeetingReport,
    MeetingType,
    RpaBusinessAnalysisReport,
)


def test_markdown_sections_have_stable_order(report: MeetingReport) -> None:
    markdown = render_report_markdown(report)
    headings = [
        "## 회의 개요",
        "## 주요 안건",
        "## 결정사항",
        "## Action Items",
        "## 리스크",
        "## 미해결 질문",
        "## 키워드",
    ]
    positions = [markdown.index(heading) for heading in headings]
    assert positions == sorted(positions)


def test_empty_lists_render_explicit_value() -> None:
    empty = MeetingReport(
        title="빈 목록 테스트",
        meeting_type=MeetingType.OTHER,
        one_line_summary="목록이 없는 회의입니다.",
        overview="테스트",
        agendas=[],
        decisions=[],
        action_items=[],
        risks=[],
        open_questions=[],
        keywords=[],
    )
    markdown = render_report_markdown(empty)
    assert markdown.count("해당 사항 없음") >= 6


def test_action_item_escapes_pipe_and_newline(report: MeetingReport) -> None:
    changed = report.model_copy(
        update={
            "action_items": [
                ActionItem(task="API | 화면\n연결", owner="민수", due_date="금요일")
            ]
        }
    )
    markdown = render_report_markdown(changed)
    assert "API \\| 화면<br>연결" in markdown


def test_rpa_analysis_uses_dedicated_sections(
    rpa_report: RpaBusinessAnalysisReport,
) -> None:
    markdown = render_report_markdown(rpa_report)
    headings = [
        "## 확인 필요 사항",
        "## 1. 업무 개요",
        "## 2. 현행 업무(AS-IS)",
        "## 3. 업무 규칙과 예외",
        "## 4. 자동화 검토",
        "## 5. 리스크·보안·선행조건",
        "## 6. 후속조치",
    ]
    positions = [markdown.index(heading) for heading in headings]
    assert positions == sorted(positions)
    assert "거래내역 대사" in markdown
    assert "금융정보 접근 권한 확인" in markdown


def test_rpa_unmentioned_items_are_not_rendered_as_confirmed_absence(
    rpa_report: RpaBusinessAnalysisReport,
) -> None:
    sparse = rpa_report.model_copy(
        update={"exceptions": [], "process_owner": "미정", "monthly_volume": "미정", "open_questions": []}
    )
    markdown = render_report_markdown(sparse)

    assert "해당 사항 없음" not in markdown
    assert "**예외사항**\n\n_인터뷰에서 확인되지 않음_" in markdown
    todo = markdown.split("## 확인 필요 사항", 1)[1].split("## 1.", 1)[0]
    assert "업무 담당자 · 월 처리량 · 예외사항" in todo
    assert markdown.index("## 확인 필요 사항") < markdown.index("## 1. 업무 개요")


def test_rpa_report_without_gaps_omits_followup_section(
    rpa_report: RpaBusinessAnalysisReport,
) -> None:
    complete = rpa_report.model_copy(update={"open_questions": []})
    assert "확인 필요 사항" not in render_report_markdown(complete)


def test_rpa_rules_are_numbered_like_evidence_labels(
    rpa_report: RpaBusinessAnalysisReport,
) -> None:
    two_rules = rpa_report.model_copy(update={"business_rules": ["규칙 가", "규칙 나"]})
    assert "1. 규칙 가\n2. 규칙 나" in render_report_markdown(two_rules)


def test_rpa_batch_summary_compares_tasks_before_details(
    rpa_report: RpaBusinessAnalysisReport, rpa_task_batch
) -> None:
    from meeting_agent.renderer import rpa_overview_rows
    from meeting_agent.schemas import RpaBusinessAnalysisBatch

    batch = RpaBusinessAnalysisBatch(
        title="재무팀 과제",
        task_segments=rpa_task_batch.tasks,
        reports=[rpa_report.model_copy(update={"monthly_volume": "미정"})],
    )
    markdown = render_report_markdown(batch)
    row = rpa_overview_rows(batch)[0]

    assert row["확인 필요"] == 2  # 월 처리량 + one open question
    assert "| T01 | 거래내역 대사 | 높음 | 일 1회 | 미정 | 약 90분 | 2 |" in markdown
    assert markdown.index("## 과제 요약") < markdown.index("## T01 · 거래내역 대사")
    assert "### 1. 업무 개요" in markdown
