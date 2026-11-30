from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from conftest import FakeOpenAI
from meeting_agent.config import Settings
from meeting_agent.integrations.notion import publish_report
from meeting_agent.renderer import render_report_markdown
from meeting_agent.schemas import (
    ActionItem, Citation, CitedReport, MeetingReport, PipelineResult, PipelineStatus,
    ReportTemplate, RpaBusinessAnalysisBatch,
)
from meeting_agent.service import run_transcript_agent
from meeting_agent.workflows.evidence import check_evidence, target_fields
from test_notion_integration import RecordingNotion, PAGE_ID


def cite(field, claim, quote, task="", source="transcript"):
    return Citation(task_id=task, field=field, claim=claim, source=source, quote=quote)


def test_revision_rechecks_final_item_order_and_missing_fields(classification, report):
    transcript = "첫 안건은 보류하고 두 번째 안건을 승인했습니다. 다음 회의에서 예산을 검토합니다."
    report = report.model_copy(update={"decisions": ["두 번째 안건 승인", "예산 검토"], "action_items": []})
    first = cite("decisions.1", report.decisions[0], "두 번째 안건을 승인했습니다")
    second = cite("decisions.2", report.decisions[1], "다음 회의에서 예산을 검토합니다")
    revised = report.model_copy(update={"decisions": list(reversed(report.decisions))})
    responses = [
        classification,
        CitedReport[MeetingReport](report=report, citations=[first]),
        CitedReport[MeetingReport](report=revised, citations=[first, second]),
    ]
    client = FakeOpenAI("", responses)
    result = run_transcript_agent(transcript, settings=Settings(max_report_retries=3), agent_runner=client)
    assert len(client.responses.calls) == 3
    assert result.status == PipelineStatus.COMPLETED_WITH_WARNING
    assert [row.claim for row in result.evidence] == revised.decisions
    assert all(row.citation is None for row in result.evidence)


def test_answer_and_transcript_evidence_must_belong_to_original_task(rpa_report, rpa_task_batch):
    first = rpa_task_batch.tasks[0].model_copy(update={"source_text": "기간을 다시 확인한다."})
    second = first.model_copy(update={"task_id": "T02", "order": 2, "source_text": "금액을 비교한다."})
    batch = RpaBusinessAnalysisBatch(title="검토", task_segments=[first, second], reports=[rpa_report]*2)
    claim = rpa_report.exceptions[0]
    answer_key = "T01.exceptions.round1"
    citations = [
        cite("exceptions.1", claim, "부분 입금은\n담당자가", "T01", answer_key),
        cite("exceptions.1", claim, "부분 입금은 담당자가", "T02", answer_key),
        cite("business_rules.1", rpa_report.business_rules[0], first.source_text, "T02"),
        cite("exceptions.9", claim, first.source_text, "T01"),
    ]
    rows, errors = check_evidence({
        "transcript": first.source_text + " " + second.source_text,
        "rpa_task_batch": rpa_task_batch.model_copy(update={"tasks": [first, second]}),
        "answer_sources": {answer_key: "부분 입금은 담당자가 확인한다."},
        "citations": citations,
    }, batch)
    # The matched quote is shown exactly as the answer wrote it, not as the model copied it.
    assert [r.citation for r in rows if r.citation] == [citations[0].model_copy(update={"quote": "부분 입금은 담당자가"})]
    assert any("exceptions.9" in error for error in errors)


@pytest.mark.parametrize("is_rpa", [False, True])
def test_citations_display_in_app_only(is_rpa, report, rpa_report, rpa_task_batch):
    quote = "원문에만 있는 인용"
    if is_rpa:
        segment = rpa_task_batch.tasks[0].model_copy(update={"source_text": quote})
        model = RpaBusinessAnalysisBatch(title="RPA", task_segments=[segment], reports=[rpa_report])
        citation = cite("exceptions.1", rpa_report.exceptions[0], quote, "T01")
    else:
        model = report
        citation = cite("decisions.1", report.decisions[0], quote)
    rows, _ = check_evidence({"transcript": quote, "citations": [citation]}, model)
    markdown = render_report_markdown(model)
    result = PipelineResult(request_id="test", status=PipelineStatus.COMPLETED_WITH_WARNING,
                            report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS if is_rpa else ReportTemplate.MEETING,
                            report=model, evidence=rows, report_markdown=markdown)
    ui = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
    ui.session_state["pipeline_result"] = result
    ui.run()
    assert not ui.exception
    assert any("근거 보기" in elem.label for elem in ui.expander)
    assert any(quote == elem.value for elem in ui.text)
    assert any("근거 확인 필요" in elem.value for elem in ui.warning)
    assert quote not in result.report_markdown
    notion = RecordingNotion()
    publish_report(markdown, Settings(enable_notion_publish=True, notion_token="mock", notion_parent_page_id=PAGE_ID), client=notion)
    assert quote not in str(notion.pages.create_calls[0])


def test_extra_citations_of_uncited_fields_do_not_fail_validation(rpa_report, rpa_task_batch):
    segment = rpa_task_batch.tasks[0]
    batch = RpaBusinessAnalysisBatch(title="검토", task_segments=[segment], reports=[rpa_report])
    quote = segment.source_text.split(".")[0]
    citations = [
        cite("title", rpa_report.title, quote, "T01"),
        cite("systems.1", "ERP", quote, "T01"),
        cite("action_items.1.task", "예외 유형 정리", quote, "T01"),
        cite("exceptions.1", rpa_report.exceptions[0], quote, "T09"),
    ]
    _, errors = check_evidence({"transcript": segment.source_text, "rpa_task_batch": rpa_task_batch,
                                "citations": citations}, batch)

    wrong = [e for e in errors if e.startswith("잘못된 근거 참조")]
    assert wrong == ["잘못된 근거 참조: T09 exceptions.1"]


def test_confirmed_checklist_details_need_evidence(rpa_report):
    from meeting_agent.workflows.evidence import target_fields

    fields = {field for field, _, _ in target_fields(rpa_report)}
    assert "dev_checklist.system_access" in fields
    unconfirmed = rpa_report.model_copy(update={"dev_checklist": [
        item.model_copy(update={"status": "미확인"}) for item in rpa_report.dev_checklist
    ]})
    assert not any(f.startswith("dev_checklist.") for f, _, _ in target_fields(unconfirmed))


def test_transcript_citation_under_the_input_tag_name_is_still_checked(rpa_report, rpa_task_batch):
    # Models often copy the <task_transcript> tag into source; the quote decides, not the label.
    segment = rpa_task_batch.tasks[0].model_copy(update={"source_text": "기간을 다시 확인한다.", "source_excerpts": []})
    batch = RpaBusinessAnalysisBatch(title="검토", task_segments=[segment], reports=[rpa_report])
    claim = rpa_report.exceptions[0]
    rows, _ = check_evidence({
        "transcript": segment.source_text,
        "rpa_task_batch": rpa_task_batch.model_copy(update={"tasks": [segment]}),
        "citations": [cite("exceptions.1", claim, "기간을 다시", "T01", "task_transcript")],
    }, batch)

    matched = next(r for r in rows if r.label.startswith("예외"))
    assert matched.citation is not None and matched.citation.source == "transcript"


def test_meeting_result_shows_open_owners_and_groups_evidence_by_section(report, classification):
    # Two decisions and two action items: evidence comes in one box per section, not one per item.
    meeting = report.model_copy(update={
        "decisions": ["금요일까지 PoC를 완성한다.", "화요일에 검토한다."],
        "action_items": [*report.action_items, ActionItem(task="회의록을 공유한다.")],
    })
    transcript = "금요일까지 PoC를 완성한다. 화요일에 검토한다. 민수는 금요일까지 화면 초안 작성. 회의록을 공유한다."
    citations = [cite(field, claim, claim) for field, _, claim in target_fields(meeting)]
    rows, errors = check_evidence({"transcript": transcript, "citations": citations}, meeting)
    assert not errors and {row.group for row in rows} == {"결정사항", "후속 조치"}

    result = PipelineResult(request_id="test", status=PipelineStatus.COMPLETED, classification=classification,
                            report=meeting, evidence=rows, report_markdown=render_report_markdown(meeting))
    ui = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
    ui.session_state["pipeline_result"] = result
    ui.run()
    assert not ui.exception
    metrics = {m.label: m.value for m in ui.metric}
    assert metrics["결정사항"] == "2" and metrics["Action Item"] == "2" and metrics["담당·기한 미정"] == "1 · 1"
    assert any("회의록을 공유한다." in w.value for w in ui.warning)
    assert [e.label for e in ui.expander if "근거 보기" in e.label] == ["결정사항 · 근거 보기 (2건)", "후속 조치 · 근거 보기 (4건)"]
