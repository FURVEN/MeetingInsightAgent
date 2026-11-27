"""Streamlit entry points for resuming an interview across sessions."""

from hashlib import sha256

import streamlit as st
from openai import OpenAI

from meeting_agent.agents.runtime import OpenAIAgentRunner
from meeting_agent.config import Settings
from meeting_agent.errors import MeetingAgentError
from meeting_agent.interview_bundle import prepare_interviews
from meeting_agent.schemas import PipelineResult
from meeting_agent.workfile import Workfile, apply_changes, open_workfile, propose_changes


def show_restore():
    with st.expander("지난 분석 이어서 열기"):
        file = st.file_uploader("작업 파일 또는 이전 분석 초안", type=["json", "md"])
        if st.button("지난 분석 열기", disabled=file is None):
            try:
                work = open_workfile(file.getvalue(), file.name)
            except MeetingAgentError as exc:
                st.error(str(exc))
                return
            rid = work.result.request_id
            st.session_state["followup-edits-" + rid] = {
                rid + "-" + key: value for key, value in work.edits.items()
            }
            for section, rows in work.materials.items():
                st.session_state[f"followup-materials-{rid}-{section}"] = rows
            st.session_state.pipeline_result = work.result
            st.rerun()


def show_continuation(result: PipelineResult, settings: Settings, api_key: str, chat_model: str, audio_model: str):
    if not result.report_markdown:
        return
    rid = result.request_id
    prefix = f"followup-materials-{rid}-"
    work = Workfile(
        version=1, result=result,
        edits={k.removeprefix(rid + "-"): v for k, v in st.session_state.get("followup-edits-" + rid, {}).items()},
        materials={k.removeprefix(prefix): v for k, v in st.session_state.items() if k.startswith(prefix)},
    )
    st.caption("작업 파일에는 전사문, 보충 답변, 분석 결과와 편집 내용이 포함됩니다. 원본 음성과 API 키는 포함되지 않습니다.")
    st.download_button("이어서 작업할 파일 저장", work.model_dump_json(), file_name="interview-work.json",
                       mime="application/json", key="work-download-" + rid)
    with st.expander("다음 인터뷰 자료 추가"):
        if result.imported_draft:
            st.caption("가져온 Markdown은 이전 분석 초안입니다. 새 인터뷰의 발언은 별도로 인용합니다.")
        revision = len(result.interview_sources)
        files = st.file_uploader("추가할 녹음·전사문", type=["txt","md","mp3","wav","mp4","webm","m4a"],
                                 accept_multiple_files=True, key=f"extra-{rid}-{revision}")
        dates = [st.date_input(f"{f.name} 인터뷰 날짜", value=None, key=f"extra-day-{rid}-{f.file_id}") for f in files]
        pending_key = "changes-" + rid
        signature = sha256(result.model_dump_json().encode()).hexdigest()
        if st.button("기존 초안과 비교", disabled=not files):
            st.session_state.pop(pending_key, None)
            try:
                key = settings.resolve_openai_api_key(api_key or None)
                with st.spinner("새 자료에서 기존 초안의 변경점을 찾는 중입니다."):
                    text, sources = prepare_interviews(
                        [(f.name, day, f.getvalue()) for f, day in zip(files, dates, strict=True)],
                        OpenAI(api_key=key), audio_model, 1, st.caption, result.glossary)
                    changes = propose_changes(result, text, sources, OpenAIAgentRunner(key), chat_model,
                                              {k: edited for k, (_, edited) in work.edits.items() if edited})
                st.session_state[pending_key] = (signature, text, sources, changes)
            except MeetingAgentError as exc:
                st.error(str(exc))
            except Exception:
                st.error("변경안을 생성하지 못했습니다. 기존 초안은 유지됩니다.")
        pending = st.session_state.get(pending_key)
        if not pending or pending[0] != signature:
            return
        _, text, sources, changes = pending
        if not changes:
            st.info("새 자료에서 반영할 변경점을 찾지 못했습니다.")
        selected = []
        for i, c in enumerate(changes):
            digest = sha256(c.model_dump_json().encode()).hexdigest()
            if st.checkbox(f"{c.task} · {c.kind} · {c.summary}", key=f"accept-{rid}-{revision}-{i}-{digest}"):
                selected.append(c)
            if c.previous_quote:
                st.text("이전 초안 · " + c.previous_quote)
            st.text(sources[c.source_number - 1].label + " · " + c.quote)
        if st.button("선택한 변경 반영 및 자료 추가" if changes else "자료만 추가", disabled=bool(changes and not selected)):
            st.session_state.pipeline_result = apply_changes(result, text, sources, selected)
            del st.session_state[pending_key]
            st.rerun()
        if st.button("변경안 취소"):
            del st.session_state[pending_key]
            st.rerun()
