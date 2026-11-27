from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from conftest import FakeOpenAI
from meeting_agent import service
from meeting_agent.config import Settings
from meeting_agent.followup import task_followups
from meeting_agent.workflows.report_generation import segment_rpa_tasks
from meeting_agent.schemas import (
    ClarificationQuestion, MaterialRequest, PipelineStatus, ReportTemplate,
    RpaReviewAction, RpaTaskBatch, RpaTaskSegment,
)


TEXT = "ERP에서 거래내역을 내려받습니다. 은행 CSV와 금액을 비교합니다. 다운로드한 파일은 공유 폴더에 저장합니다. 마감 파일은 승인 후 전달합니다."
FIRST, SECOND, THIRD, UNCLEAR = [s.strip() + "." for s in TEXT.rstrip(".").split(".")]


def segment(name, order, excerpts, hint=None):
    return RpaTaskSegment(task_id=f"T{order:02d}", order=order, task_name=name, source_text="\n".join(excerpts),
                          source_excerpts=excerpts, matched_hint=hint, segmentation_reason="인터뷰 원문")


def batch():
    return RpaTaskBatch(title="재무 인터뷰", ambiguous_excerpts=[UNCLEAR], tasks=[
        segment("파일 저장", 1, [THIRD, FIRST], "다운로드"),
        segment("거래 대사", 2, [SECOND]),
    ])


@pytest.mark.parametrize("audio", [True, False])
def test_inputs_deliver_partial_hints_without_fabricating_tasks(tmp_path, audio, classification, rpa_report, approved_rpa_review):
    client = FakeOpenAI(TEXT, [classification, batch(), rpa_report, rpa_report, approved_rpa_review, approved_rpa_review])
    kwargs = dict(task_name_hints=["  월말 정산", "", "다운로드", "다운로드"], agent_runner=client,
                  settings=Settings(), report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS)
    if audio:
        path = tmp_path / "test.wav"
        path.write_bytes(b"fixture")
        result = service.run_meeting_agent(str(path), path.name, openai_client=client, **kwargs)
    else:
        result = service.run_transcript_agent(TEXT, **kwargs)
    assert result.status == PipelineStatus.COMPLETED
    assert result.task_name_hints == ["월말 정산", "다운로드"]
    assert [s.task_name for s in result.rpa_task_batch.tasks] == ["다운로드", "거래 대사"]
    assert result.rpa_task_batch.tasks[0].source_excerpts == [FIRST, THIRD]
    assert "월말 정산" in client.responses.calls[1]["prompt"]
    assert "월말 정산" not in result.report_markdown
    assert len(client.audio.transcriptions.calls) == int(audio)

    resume = FakeOpenAI("", [rpa_report, approved_rpa_review])
    updated = service.continue_rpa_analysis(result, {}, assignments={UNCLEAR: "T02"}, settings=Settings(), agent_runner=resume)
    assert updated.rpa_task_batch.ambiguous_excerpts == []
    assert updated.rpa_task_batch.tasks[1].source_excerpts == [SECOND, UNCLEAR]
    assert [c["agent_name"] for c in resume.responses.calls] == ["RPA Answer Enricher", "RPA Completeness Reviewer"]
    assert updated.report.reports[0] == result.report.reports[0]


def test_unmatched_only_and_limit_stop_before_analysis(classification):
    empty = RpaTaskBatch(title="과제 없음", tasks=[])
    client = FakeOpenAI("", [classification, empty])
    kwargs = dict(report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS, settings=Settings(max_rpa_tasks=1), agent_runner=client)
    rejected = service.run_transcript_agent(TEXT, task_name_hints=["A", "B"], **kwargs)
    assert rejected.status == PipelineStatus.FAILED and not client.responses.calls
    result = service.run_transcript_agent(TEXT, task_name_hints=["A"], **kwargs)
    assert result.report is None and result.rpa_task_batch.tasks == []
    assert len(client.responses.calls) == 2


def test_followup_ui_answer_and_edit(monkeypatch, classification, rpa_report, approved_rpa_review):
    q = ClarificationQuestion(field="mfa", question="MFA가 적용되나요?", reason="인증 방식 설계", priority="important")
    review = approved_rpa_review.model_copy(update={
        "action": RpaReviewAction.ASK_USER, "questions": [q],
        "material_requests": [MaterialRequest(description="샘플 파일 요청", reason="열 확인")],
    })
    client = FakeOpenAI(TEXT, [classification, batch(), rpa_report, rpa_report, review, approved_rpa_review,
                               rpa_report, approved_rpa_review])
    uploads = []
    def upload(markdown, settings):
        uploads.append(markdown)
        return "https://notion.example/page"
    monkeypatch.setattr("meeting_agent.integrations.notion.publish_report", upload)
    downloads = []
    download = st.download_button
    def capture(label, *args, **kwargs):
        if label == "선택 항목 다운로드":
            downloads.append(args[0])
        return download(label, *args, **kwargs)
    monkeypatch.setattr(st, "download_button", capture)
    run, resume = service.run_transcript_agent, service.continue_rpa_analysis
    monkeypatch.setattr(service, "run_transcript_agent", lambda *a, **kw: run(*a, agent_runner=client, **kw))
    monkeypatch.setattr(service, "continue_rpa_analysis", lambda *a, **kw: resume(*a, agent_runner=client, **kw))
    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    ui = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
    def element(seq, label):
        return next(s for s in seq if s.label == label)
    element(ui.selectbox, "생성할 문서 양식").select("RPA 업무분석").run()
    element(ui.radio, "입력 방식").set_value("직접 붙여넣기").run()
    element(ui.text_area, "전사문 붙여넣기").set_value(TEXT)
    element(ui.text_area, "과제명 (선택)").set_value("다운로드").run()
    element(ui.button, "분석 시작").click().run()
    labels = [tab.label for tab in ui.tabs]
    assert not ui.exception and labels[0] == "과제별 RPA 업무분석서" and "현업 확인 정리" in labels
    assert any(label.startswith("T01 · ") for label in labels)  # one tab per task
    edit = next(s for s in ui.text_area if s.value == "샘플 파일 요청")
    edit.set_value("비식별 샘플 요청").run()
    element(ui.text_area, "답변 1").set_value("별도 인증이 필요합니다.")
    element(ui.button, "답변 반영 후 재검토").click().run()
    assert not ui.exception and ui.session_state["pipeline_result"].status == PipelineStatus.COMPLETED
    assert any(e.value == "비식별 샘플 요청" for e in ui.text_area)
    assert "[요청할 자료 · 분석가 편집] 비식별 샘플 요청" in downloads[-1]
    assert "인증이 필요합니다" in downloads[-1]
    check = next(c for c in ui.checkbox if c.key and "request:샘플 파일 요청" in c.key)
    check.uncheck().run()
    assert "비식별 샘플 요청" not in downloads[-1]
    assert any("자동 저장되지 않습니다" in info.value for info in ui.info)
    element(ui.text_input, "Notion Integration Token").set_value("mock")
    element(ui.text_input, "부모 Notion 페이지 URL").set_value("372470aeac6a8080b117f9c711b09e8a").run()
    element(ui.button, "선택 항목 Notion에 저장").click().run()
    element(ui.button, "보고서 Notion에 저장").click().run()
    assert not ui.exception
    assert uploads == [downloads[-1], ui.session_state["pipeline_result"].report_markdown]
    assert len(client.responses.calls) == 8
    assert element(ui.get("download_button"), "선택 항목 다운로드") is not None

def test_revisited_task_merges_by_hint_and_excludes_unattributed_sources():
    proposal = batch()
    proposal.tasks[0].source_excerpts = [FIRST]
    proposal.tasks.extend([
        segment("공유 폴더 저장", 3, [THIRD, UNCLEAR], "다운로드"),
        segment("정산", 4, ["전사문에 없는 원문"], "정산"),
    ])
    runner = FakeOpenAI("", [proposal])
    result = segment_rpa_tasks({"transcript": TEXT, "task_name_hints": ["정산", "다운로드"]}, runner, "mock", 10)
    tasks = result["rpa_task_batch"].tasks
    assert [t.task_name for t in tasks] == ["다운로드", "거래 대사"]
    assert tasks[0].source_excerpts == [FIRST, THIRD]
    assert UNCLEAR not in tasks[0].source_text


@pytest.mark.parametrize("answer", [None, "모름", "미정", " 현업 확인 필요. "])
def test_deferred_question_stays_visible_without_another_model_call(classification, rpa_report, approved_rpa_review, answer):
    q = ClarificationQuestion(field="auth", question="인증 주체는 누구인가요?", reason="실행 계정 설계", priority="blocking")
    review = approved_rpa_review.model_copy(update={"questions": [q], "action": RpaReviewAction.ASK_USER})
    runner = FakeOpenAI(TEXT, [classification, batch(), rpa_report, rpa_report, review, approved_rpa_review])
    initial = service.run_transcript_agent(TEXT, agent_runner=runner, report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS)
    resumed = service.continue_rpa_analysis(initial, {"T01.auth": answer} if answer else {},
                                            deferred_fields=[] if answer else ["T01.auth"], agent_runner=runner)
    assert not resumed.answer_sources
    assert resumed.clarification_round == initial.clarification_round
    assert len(runner.responses.calls) == 6
    assert resumed.notion_publish_blocked
    assert not resumed.rpa_review.questions
    assert any(row.text == q.question and row.category == "현업 확인 필요" for row in task_followups(resumed, "T01"))

def test_revision_failure_keeps_partial_handoff(classification, rpa_report):
    from meeting_agent.schemas import CitedReport, RpaBusinessAnalysisReport
    missing = CitedReport[RpaBusinessAnalysisReport](report=rpa_report, citations=[])
    runner = FakeOpenAI(TEXT, [classification, batch(), missing, missing, RuntimeError("unavailable")])
    result = service.run_transcript_agent(TEXT, report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS, agent_runner=runner)
    assert result.status == PipelineStatus.COMPLETED_WITH_WARNING
    assert any(row.category == "근거 확인 필요" for row in task_followups(result, "T01"))
    assert all(row.category != "근거가 있는 내용" for row in task_followups(result, "T01"))


def test_checklist_questions_carry_their_topic(rpa_report, approved_rpa_review, rpa_task_batch):
    from meeting_agent.followup import task_followups
    from meeting_agent.schemas import PipelineResult, RpaBusinessAnalysisBatch

    question = ClarificationQuestion(field="system_access", question="OTP를 쓰나요?", reason="인증", priority="blocking")
    review = approved_rpa_review.model_copy(update={"questions": [question]})
    batch = RpaBusinessAnalysisBatch(title="t", task_segments=rpa_task_batch.tasks, reports=[rpa_report])
    result = PipelineResult(request_id="r", status=PipelineStatus.NEEDS_INPUT, report=batch,
                            rpa_task_batch=rpa_task_batch, task_reviews={"T01": review})

    row = next(r for r in task_followups(result, "T01") if r.key == "question:system_access")
    assert row.topic == "시스템 접속·인증"
