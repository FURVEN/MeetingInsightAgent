"""The material reviewer: tools that read business files, grounding, and applying findings."""

from __future__ import annotations

import asyncio
import csv
import io
import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
from agents.tool_context import ToolContext
from openpyxl import Workbook
from streamlit.testing.v1 import AppTest

from conftest import FakeOpenAI
from meeting_agent.agents.material_reviewer import (
    MaterialSession,
    ScreenReading,
    build_material_tools,
    openai_screen_reader,
)
from meeting_agent.config import Settings
from meeting_agent.errors import InputValidationError
from meeting_agent.followup import task_followups
from meeting_agent.schemas import (
    MaterialFinding,
    MaterialReview,
    MaterialReviewResult,
    PipelineStatus,
    ReportTemplate,
)
from meeting_agent.service import apply_material_findings, review_materials_for, run_transcript_agent
from meeting_agent.tools.materials import load_materials, mask_value, table_summary
from meeting_agent.workflows.material_review import findings_to_answers, verify_findings

SCREEN = ScreenReading(
    screen_title="일별 거래내역", menu_path="회계 > 거래조회 > 일별 거래내역",
    input_fields=["조회기간", "계좌"], buttons=["조회", "엑셀 다운로드"],
    visible_text=["파일명: 거래내역_20261126.xlsx"], notes="",
)


def workbook_bytes() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "거래내역"
    sheet.append(["전일 거래내역"])
    sheet.append(["거래일자", "계좌번호", "입금액", "거래처"])
    sheet.append(["2026-11-26", "110-123-456789", 1250000, "홍길동상사"])
    sheet.append(["2026-11-26", "220-987-654321", 480000, "가상물산"])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def call(tool, **arguments) -> str:
    payload = json.dumps(arguments, ensure_ascii=False)
    context = ToolContext(context=None, tool_name=tool.name, tool_call_id="call", tool_arguments=payload)
    return asyncio.run(tool.on_invoke_tool(context, payload))


def finding(**overrides) -> MaterialFinding:
    values = dict(task_id="T01", checklist_key="input_spec", status="확인됨",
                  detail="거래내역 시트, 열: 거래일자(날짜)·계좌번호·입금액(숫자)·거래처", missing="",
                  source_file="샘플.xlsx", location="거래내역 시트 2행", observed=["거래일자", "입금액"])
    return MaterialFinding(**{**values, **overrides})


def test_materials_are_limited_by_type_size_and_count() -> None:
    assert [m.kind for m in load_materials([("a.xlsx", b"x"), ("b.PNG", b"x"), ("c.csv", b"x")])] == ["table", "image", "table"]
    for files, message in (
        ([("memo.pdf", b"x")], "엑셀"),
        ([("a.png", b"")], "비어"),
        ([(f"{i}.png", b"x") for i in range(6)], "화면 캡처는"),
        ([("a.csv", b"x"), ("a.csv", b"y")], "두 번"),
        ([], "하나 이상"),
    ):
        with pytest.raises(InputValidationError, match=message):
            load_materials(files)


@pytest.mark.parametrize(("value", "shape"), [
    ("2026-01-05", "9999-99-99"), ("홍길동", "한글3자"), ("1,250,000", "9,999,999"),
    ("a.kim@Corp.com", "a.aaa@Aaaa.aaa"), (1250000.0, "9999999"), (None, ""),
])
def test_values_keep_only_their_shape(value, shape) -> None:
    assert mask_value(value) == shape


def test_spreadsheet_summary_shows_layout_but_no_values() -> None:
    material = load_materials([("샘플.xlsx", workbook_bytes())])[0]
    summary = table_summary(material)
    text = json.dumps(summary, ensure_ascii=False)

    assert summary["header_row"] == 2 and summary["row_count"] == 2
    assert [c["name"] for c in summary["columns"]] == ["거래일자", "계좌번호", "입금액", "거래처"]
    assert [c["format"] for c in summary["columns"]] == ["날짜", "텍스트", "숫자", "텍스트"]
    for secret in ("110-123-456789", "1250000", "홍길동상사", "가상물산"):
        assert secret not in text


def test_cp949_csv_with_semicolons_is_read() -> None:
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=";").writerows([["거래일자", "금액"], ["2026-11-26", "1,000"]])
    material = load_materials([("bank.csv", buffer.getvalue().encode("cp949"))])[0]
    summary = table_summary(material)
    assert [c["name"] for c in summary["columns"]] == ["거래일자", "금액"]
    assert summary["sample_rows_masked"] == [{"거래일자": "9999-99-99", "금액": "9,999"}]


def test_tools_record_what_they_showed_and_report_progress() -> None:
    materials = load_materials([("샘플.xlsx", workbook_bytes()), ("erp.png", b"img")])
    progress: list[str] = []
    session = MaterialSession({m.name: m for m in materials}, progress=progress.append)
    tools = {tool.name: tool for tool in build_material_tools(session, lambda material, focus: SCREEN)}

    assert "화면 캡처" in call(tools["list_materials"])
    assert "거래일자" in call(tools["read_table"], file_name="샘플.xlsx", sheet_name="")
    assert "일별 거래내역" in call(tools["look_at_screen"], file_name="erp.png", focus="메뉴 경로")
    assert "표 자료가 아닙니다" in call(tools["read_table"], file_name="erp.png", sheet_name="")

    assert set(session.observations) == {"샘플.xlsx", "erp.png"}
    assert progress == []  # queued, because tools run outside the UI thread
    session.flush()
    assert any("erp.png" in line for line in progress)


def test_tool_progress_reaches_the_ui_only_from_the_calling_thread() -> None:
    import threading

    caller = threading.get_ident()
    shown: list[str] = []

    def ui_write(message: str) -> None:
        # Streamlit raises outside its script thread; so does this stand-in.
        if threading.get_ident() != caller:
            raise RuntimeError("missing ScriptRunContext")
        shown.append(message)

    session = MaterialSession({m.name: m for m in load_materials([("샘플.xlsx", workbook_bytes())])}, progress=ui_write)
    tools = {tool.name: tool for tool in build_material_tools(session, lambda material, focus: SCREEN)}

    result = call(tools["read_table"], file_name="샘플.xlsx", sheet_name="")  # the SDK runs this in a worker thread
    assert "거래일자" in result  # the tool did not fail on the UI write
    session.flush()
    assert shown == ["📄 샘플.xlsx · 첫 시트 확인"]


def test_findings_must_be_backed_by_the_tools_own_output() -> None:
    session = MaterialSession({m.name: m for m in load_materials([("샘플.xlsx", b"x")])})
    session.record("샘플.xlsx", json.dumps({"columns": ["거래일자", "입금액"]}, ensure_ascii=False))
    kept, rejected = verify_findings(
        [
            finding(),
            finding(observed=["승인번호"]),  # a column the tool never showed
            finding(task_id="T09"),
            finding(source_file="없는파일.xlsx"),
            finding(observed=[]),
        ],
        session,
        {"T01"},
    )
    assert kept == [finding()] and rejected == 4


def test_review_runs_the_agent_over_several_turns_and_keeps_grounded_findings(
    classification, rpa_task_batch, rpa_report, approved_rpa_review
) -> None:
    open_report = rpa_report.model_copy(update={"dev_checklist": [
        item.model_copy(update={"status": "미확인", "detail": ""}) if item.key == "input_spec" else item
        for item in rpa_report.dev_checklist
    ]})
    first = FakeOpenAI(rpa_task_batch.tasks[0].source_text,
                       [classification, rpa_task_batch, open_report, approved_rpa_review])
    result = run_transcript_agent(rpa_task_batch.tasks[0].source_text, settings=Settings(), agent_runner=first,
                                  report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS)

    def agent_turn(agent):
        tools = {tool.name: tool for tool in agent.tools}
        call(tools["read_table"], file_name="샘플.xlsx", sheet_name="")
        return MaterialReview(findings=[finding(), finding(checklist_key="output_spec", observed=["결과파일명"])],
                              notes=["확인된 산출물 명세와 다른 열이 있습니다."])

    runner = FakeOpenAI("", [agent_turn])
    review = review_materials_for(result, [("샘플.xlsx", workbook_bytes())], settings=Settings(),
                                  agent_runner=runner, vision_client=runner)

    call_record = runner.responses.calls[0]
    assert call_record["agent_name"] == "Material Reviewer" and call_record["max_turns"] == 12
    assert call_record["tool_names"] == ["list_materials", "read_table", "look_at_screen"]
    assert "input_spec" in call_record["prompt"]  # the open item is handed to the agent
    assert [f.checklist_key for f in review.findings] == ["input_spec"] and review.rejected == 1
    assert review.notes and not review.errors


def test_review_reports_bad_files_without_raising(classification, rpa_task_batch) -> None:
    from meeting_agent.schemas import PipelineResult

    result = PipelineResult(request_id="r", status=PipelineStatus.COMPLETED)
    review = review_materials_for(result, [("memo.pdf", b"x")], settings=Settings(),
                                  agent_runner=FakeOpenAI("", []), vision_client=object())
    assert review.errors and "엑셀" in review.errors[0]


def test_screen_reader_calls_the_vision_model_and_records_usage() -> None:
    calls = []

    class Responses:
        def parse(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(output_parsed=SCREEN, usage=SimpleNamespace(input_tokens=900, output_tokens=80, total_tokens=980))

    metrics = []
    reader = openai_screen_reader(SimpleNamespace(responses=Responses()), "gpt-6.1-sol", metrics)
    material = load_materials([("erp.png", b"\x89PNG")])[0]

    assert reader(material, "메뉴 경로") == SCREEN
    image = calls[0]["input"][0]["content"][1]
    assert image["type"] == "input_image" and image["image_url"].startswith("data:image/png;base64,")
    assert calls[0]["reasoning"] == {"effort": "low"}
    assert metrics[0].agent_name == "Screen Reader (VLM)" and metrics[0].total_tokens == 980


def test_approved_findings_update_a_finished_analysis_through_the_answer_path(
    classification, rpa_task_batch, rpa_report, approved_rpa_review
) -> None:
    first = FakeOpenAI(rpa_task_batch.tasks[0].source_text,
                       [classification, rpa_task_batch, rpa_report, approved_rpa_review])
    result = run_transcript_agent(rpa_task_batch.tasks[0].source_text, settings=Settings(), agent_runner=first,
                                  report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS)
    assert result.status == PipelineStatus.COMPLETED

    second = FakeOpenAI(rpa_task_batch.tasks[0].source_text, [rpa_report, approved_rpa_review])
    updated = apply_material_findings(result, [finding()], settings=Settings(), agent_runner=second)

    assert updated.status != PipelineStatus.FAILED, updated.errors
    assert updated.answer_sources == {"T01.input_spec.material1": findings_to_answers([finding()])["T01.input_spec"]}
    assert updated.clarification_round == result.clarification_round  # materials do not use up a round
    assert second.responses.calls[0]["agent_name"] == "RPA Answer Enricher"
    row = next(r for r in task_followups(updated, "T01") if r.key == "answer:T01.input_spec.material1")
    assert row.category == "자료 확인" and row.topic == "입력 자료 명세"


def test_answers_name_their_source_file_and_combine_per_item() -> None:
    answers = findings_to_answers([finding(), finding(source_file="b.png", location="조회 화면", detail="조회기간 입력",
                                                      missing="계좌 선택 기준")])
    assert answers == {"T01.input_spec": (
        "[자료 샘플.xlsx · 거래내역 시트 2행] 거래내역 시트, 열: 거래일자(날짜)·계좌번호·입금액(숫자)·거래처\n"
        "[자료 b.png · 조회 화면] 조회기간 입력 (추가 확인: 계좌 선택 기준)"
    )}


def test_analyst_applies_selected_findings_from_the_result_screen(
    monkeypatch, classification, rpa_task_batch, rpa_report, approved_rpa_review
) -> None:
    first = FakeOpenAI(rpa_task_batch.tasks[0].source_text,
                       [classification, rpa_task_batch, rpa_report, approved_rpa_review])
    result = run_transcript_agent(rpa_task_batch.tasks[0].source_text, settings=Settings(), agent_runner=first,
                                  report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS)
    applied = []

    def fake_apply(previous, selected, **kwargs):
        applied.append(selected)
        return previous.model_copy(update={"answer_sources": {"T01.input_spec.material1": "자료"}})

    monkeypatch.setattr("meeting_agent.material_ui.apply_material_findings", fake_apply)
    ui = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
    ui.session_state["pipeline_result"] = result
    signature = sha256(result.model_dump_json().encode()).hexdigest()
    ui.session_state["materials-" + result.request_id] = (
        signature, MaterialReviewResult(findings=[finding(), finding(checklist_key="output_spec")], rejected=1)
    )
    ui.run()

    boxes = [box for box in ui.checkbox if box.label.startswith("T01 · ")]
    assert [box.label for box in boxes] == ["T01 · 입력 자료 명세 · 확인됨", "T01 · 산출물 명세 · 확인됨"]
    boxes[1].uncheck().run()
    next(button for button in ui.button if button.label == "선택한 내용 반영").click().run()

    assert not ui.exception
    assert [f.checklist_key for f in applied[0]] == ["input_spec"]
    assert ui.session_state["pipeline_result"].answer_sources == {"T01.input_spec.material1": "자료"}


def test_partly_filled_items_stay_on_the_question_sheet_with_what_is_still_missing(
    classification, rpa_task_batch, rpa_report, approved_rpa_review
) -> None:
    first = FakeOpenAI(rpa_task_batch.tasks[0].source_text,
                       [classification, rpa_task_batch, rpa_report, approved_rpa_review])
    result = run_transcript_agent(rpa_task_batch.tasks[0].source_text, settings=Settings(), agent_runner=first,
                                  report_template=ReportTemplate.RPA_BUSINESS_ANALYSIS)
    # The enricher applies the material but the item is still only partly known.
    partly = rpa_report.model_copy(update={"dev_checklist": [
        item.model_copy(update={"status": "일부 확인", "detail": "ERP 화면 메뉴 경로 확인",
                                "missing": "엑셀 다운로드 후 저장 대화상자는 어떻게 다루나요?"})
        if item.key == "screen_navigation" else item
        for item in rpa_report.dev_checklist
    ]})
    second = FakeOpenAI(rpa_task_batch.tasks[0].source_text, [partly, approved_rpa_review])
    updated = apply_material_findings(result, [finding(checklist_key="screen_navigation")],
                                      settings=Settings(), agent_runner=second)

    rows = {row.key: row for row in task_followups(updated, "T01")}
    assert "answer:T01.screen_navigation.material1" in rows  # what the material showed
    question = rows["question:screen_navigation"]  # and what is still to ask
    assert question.text == "엑셀 다운로드 후 저장 대화상자는 어떻게 다루나요?"
    assert question.topic == "화면·메뉴 경로"
