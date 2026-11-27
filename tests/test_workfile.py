from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from conftest import FakeOpenAI
from meeting_agent.errors import InputValidationError
from meeting_agent.schemas import InterviewChange, InterviewSource
from meeting_agent.workfile import ChangeSet, Workfile, apply_changes, open_workfile, propose_changes


def test_restore_review_and_roundtrip():
    result = open_workfile("# 업무\n로그인은 수동".encode(), "old.md").result
    text = "로그인은 OTP 사용"
    sources = [InterviewSource(label="두 번째 인터뷰", start=0, end=len(text))]
    change = InterviewChange(task="자료 다운로드", kind="변경", previous_quote="로그인은 수동",
                             summary="로그인 시 OTP를 사용한다.", source_number=1, quote="OTP 사용", question_field="")
    checked = propose_changes(result, text, sources, FakeOpenAI("", [ChangeSet(changes=[change])]), "mock")
    updated = apply_changes(result, text, sources, checked)
    assert not result.accepted_changes and updated.transcript_source_label("OTP 사용") == "두 번째 인터뷰"
    work = Workfile(version=1, result=updated, edits={"T01-question:otp": (False, "담당자 확인")})
    restored = open_workfile(work.model_dump_json().encode(), "saved.json")
    assert restored.result.export_markdown == updated.export_markdown
    assert change.summary in restored.result.export_markdown and restored.edits == work.edits
    assert restored.result.request_id != updated.request_id
    with pytest.raises(InputValidationError):
        propose_changes(result, text, sources, FakeOpenAI("", [ChangeSet(changes=[change.model_copy(update={"quote": "없는 인용"})])]), "mock")


def test_restore_and_accept_through_app(monkeypatch):
    change = InterviewChange(task="정산", kind="추가", previous_quote="", summary="승인은 팀장이 한다.",
                             source_number=1, quote="팀장이 승인", question_field="")
    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setattr("meeting_agent.workfile_ui.OpenAIAgentRunner", lambda key: FakeOpenAI("", [ChangeSet(changes=[change])]))
    ui = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run()
    def get(items, label):
        return next(w for w in items if w.label == label)
    get(ui.file_uploader, "작업 파일 또는 이전 분석 초안").set_value(("old.md", b"# Previous draft", "text/markdown")).run()
    get(ui.button, "지난 분석 열기").click().run()
    get(ui.file_uploader, "추가할 녹음·전사문").set_value([("new.txt", "팀장이 승인".encode(), "text/plain")]).run()
    get(ui.button, "기존 초안과 비교").click().run()
    assert not ui.exception and not ui.session_state["pipeline_result"].accepted_changes
    assert get(ui.button, "선택한 변경 반영 및 자료 추가").disabled
    get(ui.checkbox, "정산 · 추가 · 승인은 팀장이 한다.").check().run()
    get(ui.button, "선택한 변경 반영 및 자료 추가").click().run()
    assert not ui.exception
    assert change.summary in ui.session_state["pipeline_result"].export_markdown
