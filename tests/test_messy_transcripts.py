"""Messy speech-to-text transcripts: matching, interpretation notes and the glossary."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from conftest import FakeOpenAI
from meeting_agent.config import Settings
from meeting_agent.glossary import (
    format_glossary,
    glossary_candidates,
    glossary_hint,
    parse_glossary,
)
from meeting_agent.renderer import render_report_markdown, rpa_followup_count
from meeting_agent.schemas import (
    Citation,
    PipelineResult,
    PipelineStatus,
    ReportTemplate,
    RpaBusinessAnalysisBatch,
    RpaTaskBatch,
    TranscriptInterpretation,
)
from meeting_agent.service import continue_rpa_analysis, run_meeting_agent, run_transcript_agent
from meeting_agent.text_match import locate
from meeting_agent.workfile import Workfile, open_workfile
from meeting_agent.workflows.evidence import check_evidence
from meeting_agent.workflows.report_generation import segment_rpa_tasks
from meeting_agent.workflows.report_validation import ground_interpretations
from meeting_agent.workflows.rpa_review import detect_rpa_gaps

MESSY = "담당자가 이알피 들어가서 로그인하고 받아서 그거를 공유폴더 에 넣어요 거기다 넣어두면 다른 사람들이 보고"


def reading(original: str, interpreted: str, confidence: str = "높음", kind: str = "용어") -> TranscriptInterpretation:
    return TranscriptInterpretation(original=original, interpreted=interpreted, kind=kind,
                                    basis="앞뒤 문맥", confidence=confidence)


def test_locate_ignores_spacing_and_punctuation_but_not_letters() -> None:
    assert locate("그거를 공유 폴더에 넣어요.", MESSY) == "그거를 공유폴더 에 넣어요"
    assert locate("이알피 들어가서", MESSY) == "이알피 들어가서"  # verbatim copies stay as they are
    assert locate("공유 폴더에 저장", MESSY) is None
    assert locate(" ... ", MESSY) is None


def test_segmenter_keeps_an_excerpt_whose_spacing_the_model_tidied(rpa_task_batch: RpaTaskBatch) -> None:
    tidied = rpa_task_batch.tasks[0].model_copy(
        update={"source_text": "그거를 공유 폴더에 넣어요", "source_excerpts": ["그거를 공유 폴더에 넣어요"]}
    )
    client = FakeOpenAI("", [rpa_task_batch.model_copy(update={"tasks": [tidied]})])
    batch = segment_rpa_tasks({"transcript": MESSY}, client, "test", 5)["rpa_task_batch"]

    assert [task.source_text for task in batch.tasks] == ["그거를 공유폴더 에 넣어요"]


def test_evidence_accepts_tidied_quotes_and_shows_the_original(rpa_report, rpa_task_batch) -> None:
    segment = rpa_task_batch.tasks[0].model_copy(update={"source_text": MESSY, "source_excerpts": []})
    other = segment.model_copy(update={"task_id": "T02", "order": 2, "source_text": "다른 과제 설명입니다"})
    report = rpa_report.model_copy(update={"business_rules": ["공유 폴더에 저장한다."], "exceptions": [],
                                           "process_steps": [], "dev_checklist": []})
    batch = RpaBusinessAnalysisBatch(title="t", task_segments=[segment, other], reports=[report, report])
    cite = lambda task: Citation(task_id=task, field="business_rules.1", claim="공유 폴더에 저장한다.",
                                 source="transcript", quote="그거를 공유 폴더에 넣어요.")
    rows, _ = check_evidence({"transcript": MESSY + " 다른 과제 설명입니다",
                              "rpa_task_batch": rpa_task_batch.model_copy(update={"tasks": [segment, other]}),
                              "citations": [cite("T01"), cite("T02")]}, batch)

    by_group = {row.group.split(" · ")[0]: row for row in rows}
    assert by_group["T01"].citation.quote == "그거를 공유폴더 에 넣어요"
    assert by_group["T02"].citation is None  # the quote is not in T02's own source


def test_interpretations_must_point_at_the_task_source() -> None:
    kept = ground_interpretations(
        [reading("이알피", "ERP"), reading("에스에이피", "SAP"), reading("이알피", "ERP 중복")],
        [MESSY],
    )
    assert [(item.original, item.interpreted) for item in kept] == [("이알피", "ERP")]


def test_uncertain_readings_become_questions_and_notes(rpa_report) -> None:
    report = rpa_report.model_copy(update={"interpretations": [
        reading("이알피", "ERP"),
        reading("거기다", "공유 폴더", confidence="낮음", kind="지시·생략"),
    ]})
    questions = [q for q in detect_rpa_gaps(report) if q.field.startswith("interpretation_")]
    markdown = render_report_markdown(report)

    assert [q.question for q in questions] == ["‘거기다’은(는) ‘공유 폴더’라는 뜻이 맞나요?"]
    assert rpa_followup_count(report) == 2  # the fixture's open question + one uncertain reading
    assert "**원문 해석 확인** 1건" in markdown
    assert "- ‘이알피’ → **ERP** · 용어 · 확신 높음" in markdown
    assert "확신 낮음 (확인 필요)" in markdown
    assert markdown.index("## 원문 해석 메모") < markdown.index("## 1. 개발 착수 체크리스트")


def test_uncertain_reading_question_is_labelled_for_the_question_sheet(rpa_report, rpa_task_batch, approved_rpa_review):
    from meeting_agent.followup import task_followups

    report = rpa_report.model_copy(update={"interpretations": [reading("거기다", "공유 폴더", confidence="낮음")]})
    review = approved_rpa_review.model_copy(update={"questions": detect_rpa_gaps(report)})
    batch = RpaBusinessAnalysisBatch(title="t", task_segments=rpa_task_batch.tasks, reports=[report])
    result = PipelineResult(request_id="r", status=PipelineStatus.NEEDS_INPUT, report=batch,
                            rpa_task_batch=rpa_task_batch, task_reviews={"T01": review})

    row = next(r for r in task_followups(result, "T01") if r.key == "question:interpretation_1")
    assert row.topic == "원문 해석 확인"


def test_glossary_text_round_trip_and_stt_hint() -> None:
    glossary = parse_glossary("이알피 = ERP\n\n씨에스브이 → CSV\n잘못된 줄\n엠에프에이 -> MFA")
    assert glossary == {"이알피": "ERP", "씨에스브이": "CSV", "엠에프에이": "MFA"}
    assert parse_glossary(format_glossary(glossary)) == glossary
    assert glossary_hint(glossary) == "용어: ERP, CSV, MFA"
    assert glossary_hint({}) == ""
    assert len(glossary_hint({str(i): "용어" + "가" * 20 + str(i) for i in range(40)})) <= 300


def test_glossary_candidates_come_from_term_readings_not_yet_saved(rpa_report, rpa_task_batch) -> None:
    report = rpa_report.model_copy(update={"interpretations": [
        reading("이알피", "ERP"), reading("씨에스브이", "CSV"), reading("거기다", "공유 폴더", kind="지시·생략"),
        reading("가상 은행 포탈에서 받는 씨에스브이 파일", "가상 은행 포털의 CSV 파일"),  # a phrase, not a term
        reading("포탈", "포털에서 받은 파일로 해석한다."),  # an explanation, not a standard term
    ]})
    batch = RpaBusinessAnalysisBatch(title="t", task_segments=rpa_task_batch.tasks, reports=[report])
    result = PipelineResult(request_id="r", status=PipelineStatus.COMPLETED, report=batch, glossary={"이알피": "ERP"})

    assert glossary_candidates(result) == {"씨에스브이": "CSV"}


def test_glossary_reaches_stt_and_prompts_and_survives_resume(
    tmp_path, classification, rpa_task_batch, rpa_report, approved_rpa_review
) -> None:
    from meeting_agent.schemas import ClarificationQuestion, RpaReviewAction

    audio = tmp_path / "meeting.wav"
    audio.write_bytes(b"fake-audio")
    ask = approved_rpa_review.model_copy(update={
        "action": RpaReviewAction.ASK_USER,
        "questions": [ClarificationQuestion(field="mfa", question="MFA를 쓰나요?", reason="인증", priority="important")],
    })
    client = FakeOpenAI(rpa_task_batch.tasks[0].source_text,
                        [classification, rpa_task_batch, rpa_report, ask, rpa_report, approved_rpa_review])
    glossary = {"이알피": "ERP"}
    result = run_meeting_agent(str(audio), "meeting.wav", report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS,
                               glossary=glossary, settings=Settings(), openai_client=client, agent_runner=client)

    assert client.audio.transcriptions.calls[0]["prompt"] == "용어: ERP"
    assert "<glossary>" in client.responses.calls[1]["prompt"]  # segmenter
    assert "<glossary>" in client.responses.calls[2]["prompt"]  # analyst
    assert result.glossary == glossary

    resumed = continue_rpa_analysis(result, {"T01.mfa": "OTP를 씁니다."}, settings=Settings(), agent_runner=client)
    assert resumed.glossary == glossary
    assert "<glossary>" in client.responses.calls[4]["prompt"]  # answer enricher


def test_glossary_is_saved_in_the_work_file(rpa_task_batch) -> None:
    result = PipelineResult(request_id="r", status=PipelineStatus.COMPLETED, report_markdown="# 초안",
                            glossary={"이알피": "ERP"})
    restored = open_workfile(Workfile(version=1, result=result).model_dump_json().encode(), "work.json")
    assert restored.result.glossary == {"이알피": "ERP"}


def test_analyst_saves_the_suggested_glossary_from_the_result_screen(rpa_report, rpa_task_batch) -> None:
    report = rpa_report.model_copy(update={"interpretations": [reading("이알피", "ERP")]})
    batch = RpaBusinessAnalysisBatch(title="t", task_segments=rpa_task_batch.tasks, reports=[report])
    result = PipelineResult(request_id="r", status=PipelineStatus.COMPLETED, report=batch,
                            report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS, rpa_task_batch=rpa_task_batch,
                            report_markdown=render_report_markdown(batch))
    ui = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
    ui.session_state["pipeline_result"] = result
    ui.run()

    box = next(area for area in ui.text_area if area.label == "용어집")
    assert box.value == "이알피 = ERP"
    box.set_value("이알피 = ERP\n씨에스브이 = CSV").run()
    next(button for button in ui.button if button.label == "용어집 저장").click().run()

    assert not ui.exception
    assert ui.session_state["pipeline_result"].glossary == {"이알피": "ERP", "씨에스브이": "CSV"}
    glossary_input = next(area for area in ui.text_area if area.label == "용어집 입력")
    assert glossary_input.value == "이알피 = ERP\n씨에스브이 = CSV"  # prefilled for the next analysis


def test_transcript_analysis_carries_the_glossary(classification, report) -> None:
    client = FakeOpenAI("unused", [classification, report])
    transcript = "오늘 회의에서는 이알피 연동 범위를 논의했습니다. 민수는 금요일까지 화면 초안을 만들기로 결정했습니다."
    result = run_transcript_agent(transcript, glossary={"이알피": "ERP"},
                                  settings=Settings(), agent_runner=client)
    assert result.glossary == {"이알피": "ERP"}
    assert "<glossary>" in client.responses.calls[1]["prompt"]  # meeting writer


def test_a_claim_can_cite_separate_passages_of_its_own_task(rpa_report, rpa_task_batch) -> None:
    from meeting_agent.text_match import locate_all

    source = "다 맞으면 정상이라고 표시해요\n안 맞는 건요?\n부분 입금 된 거는 담당자가 판단해요"
    assert locate_all("다 맞으면 정상이라고 표시해요\n부분 입금 된 거는 담당자가 판단해요", source) == (
        "다 맞으면 정상이라고 표시해요\n부분 입금 된 거는 담당자가 판단해요"
    )
    assert locate_all("다 맞으면 정상이라고 표시해요 … 팀장 승인", source) is None  # every passage must be there

    segment = rpa_task_batch.tasks[0].model_copy(update={"source_text": source, "source_excerpts": []})
    report = rpa_report.model_copy(update={"business_rules": ["정상 표시, 부분 입금은 담당자 판단"], "exceptions": [],
                                           "process_steps": [], "dev_checklist": []})
    batch = RpaBusinessAnalysisBatch(title="t", task_segments=[segment], reports=[report])
    citation = Citation(task_id="T01", field="business_rules.1", claim="정상 표시, 부분 입금은 담당자 판단",
                        source="transcript", quote="다 맞으면 정상이라고 표시해요\n부분 입금 된 거는 담당자가 판단해요")
    rows, errors = check_evidence({"transcript": source, "citations": [citation],
                                   "rpa_task_batch": rpa_task_batch.model_copy(update={"tasks": [segment]})}, batch)
    assert rows[0].citation is not None and not errors


def test_cited_passages_may_come_from_different_excerpts_of_the_task(rpa_report, rpa_task_batch) -> None:
    transcript = "다 맞으면 정상이라고 표시해요\n안 맞는 건요?\n부분 입금 된 거는 담당자가 판단해요\n다른 과제 이야기"
    segment = rpa_task_batch.tasks[0].model_copy(update={
        "source_text": "다 맞으면 정상이라고 표시해요\n부분 입금 된 거는 담당자가 판단해요",
        "source_excerpts": ["다 맞으면 정상이라고 표시해요", "부분 입금 된 거는 담당자가 판단해요"],
    })
    report = rpa_report.model_copy(update={"business_rules": ["정상 표시, 부분 입금은 담당자 판단"], "exceptions": [],
                                           "process_steps": [], "dev_checklist": []})
    batch = RpaBusinessAnalysisBatch(title="t", task_segments=[segment], reports=[report])
    cited = lambda quote: Citation(task_id="T01", field="business_rules.1", claim="정상 표시, 부분 입금은 담당자 판단",
                                   source="transcript", quote=quote)
    state = {"transcript": transcript, "rpa_task_batch": rpa_task_batch.model_copy(update={"tasks": [segment]})}

    rows, _ = check_evidence({**state, "citations": [cited("다 맞으면 정상이라고 표시해요\n부분 입금 된 거는 담당자가 판단해요")]}, batch)
    assert rows[0].citation is not None
    rows, _ = check_evidence({**state, "citations": [cited("다 맞으면 정상이라고 표시해요\n다른 과제 이야기")]}, batch)
    assert rows[0].citation is None  # a passage from outside the task does not count
