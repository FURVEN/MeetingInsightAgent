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
        "## 1. 업무 기본정보",
        "## 3. 현행 업무(AS-IS) 요약",
        "## 4. 현행 프로세스 단계",
        "## 9. 자동화 검토",
        "## 11. 리스크 및 보안 고려사항",
        "## 13. 후속조치",
    ]
    positions = [markdown.index(heading) for heading in headings]
    assert positions == sorted(positions)
    assert "거래내역 대사" in markdown
    assert "금융정보 접근 권한 확인" in markdown
