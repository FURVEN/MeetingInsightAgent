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


def test_rpa_analysis_puts_development_information_first(
    rpa_report: RpaBusinessAnalysisReport,
) -> None:
    markdown = render_report_markdown(rpa_report)
    headings = [
        "## 확인 필요 사항",
        "## 1. 개발 착수 체크리스트",
        "## 2. 업무 개요",
        "## 3. 현행 업무(AS-IS)",
        "## 4. 업무 규칙과 예외",
        "## 5. 자동화 범위",
        "## 6. 보안·선행조건",
        "## 7. 후속조치",
        "## 부록. 도입 검토",
    ]
    positions = [markdown.index(heading) for heading in headings]
    assert positions == sorted(positions)
    assert "| **11/11** |" in markdown  # every checklist item in the fixture is confirmed
    assert "- **시스템 접속·인증** · 확인됨\n  - 확인된 내용: 시스템 접속·인증 확인 내용\n" in markdown
    assert "금융정보 접근 권한 확인" in markdown


def test_rpa_open_checklist_items_lead_the_task(rpa_report: RpaBusinessAnalysisReport) -> None:
    checklist = [
        item.model_copy(update={"status": "일부 확인", "missing": "MFA를 쓰나요?"})
        if item.key == "system_access"
        else item.model_copy(update={"status": "미확인", "detail": ""})
        if item.key == "input_spec"
        else item
        for item in rpa_report.dev_checklist
    ]
    gaps = rpa_report.model_copy(update={"dev_checklist": checklist, "open_questions": [], "process_owner": "미정"})
    markdown = render_report_markdown(gaps)

    todo = markdown.split("## 확인 필요 사항", 1)[1].split("## 1.", 1)[0]
    assert "시스템 접속·인증 · 입력 자료 명세 · 업무 담당자" in todo
    assert "| **9/11** |" in markdown
    assert (
        "- **시스템 접속·인증** · **일부 확인**\n  - 확인된 내용: 시스템 접속·인증 확인 내용\n"
        "  - 추가 확인: MFA를 쓰나요?"
    ) in markdown
    assert "- **입력 자료 명세** · **미확인**\n- **산출물 명세**" in markdown  # no empty detail line


def test_rpa_unmentioned_items_are_not_rendered_as_confirmed_absence(
    rpa_report: RpaBusinessAnalysisReport,
) -> None:
    sparse = rpa_report.model_copy(update={"exceptions": [], "pain_points": []})
    markdown = render_report_markdown(sparse)

    assert "해당 사항 없음" not in markdown
    assert "**예외사항**\n\n_인터뷰에서 확인되지 않음_" in markdown
    assert "**현행 문제점**\n\n_인터뷰에서 확인되지 않음_" in markdown


def test_report_saved_before_checklist_says_so(rpa_report: RpaBusinessAnalysisReport) -> None:
    markdown = render_report_markdown(rpa_report.model_copy(update={"dev_checklist": []}))
    assert "| **-** |" in markdown
    assert "체크리스트를 도입하기 전의 분석입니다" in markdown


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
        reports=[rpa_report],
    )
    markdown = render_report_markdown(batch)
    row = rpa_overview_rows(batch)[0]

    assert row["확인 필요"] == 1  # the fixture's one open question
    assert "| T01 | 거래내역 대사 | 11/11 | 1 | 일 1회 | 약 1,000건 | 약 90분 | 높음 |" in markdown
    assert markdown.index("## 과제 요약") < markdown.index("## T01 · 거래내역 대사")
    assert "### 1. 개발 착수 체크리스트" in markdown
