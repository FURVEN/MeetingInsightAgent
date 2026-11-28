"""Streamlit section where the material reviewer reads business files and proposes updates."""

from __future__ import annotations

from hashlib import sha256

import streamlit as st

from meeting_agent.config import Settings
from meeting_agent.dev_checklist import CHECKLIST_BY_KEY
from meeting_agent.schemas import PipelineResult, PipelineStatus, RpaBusinessAnalysisBatch
from meeting_agent.service import apply_material_findings, review_materials_for


def _pending_key(result: PipelineResult) -> str:
    return "materials-" + result.request_id


def show_material_review(
    result: PipelineResult,
    settings: Settings,
    api_key: str,
    chat_model: str,
    step_labels: dict[str, str],
) -> None:
    if result.imported_draft or not isinstance(result.report, RpaBusinessAnalysisBatch):
        return
    rid = result.request_id
    signature = sha256(result.model_dump_json().encode()).hexdigest()
    pending = st.session_state.get(_pending_key(result))
    with st.expander("현업 자료로 보완 (Agent)", expanded=bool(pending)):
        st.caption(
            "현업이 보낸 샘플 엑셀·CSV와 화면 캡처를 Agent가 직접 열어 보고, 아직 확인되지 않은 개발 착수 항목을 "
            "채울 변경안을 만듭니다. 표의 값은 형식만 전송하고(예: 2026-01-05 → 9999-99-99), 화면 캡처는 그대로 "
            "전송하니 개인정보를 가린 뒤 올려 주세요. 변경안은 선택한 것만 반영합니다."
        )
        files = st.file_uploader(
            "현업 자료", type=["xlsx", "csv", "png", "jpg", "jpeg"], accept_multiple_files=True,
            key=f"materials-files-{rid}",
        )
        if st.button("자료 검토", disabled=not files, key=f"materials-run-{rid}"):
            status = st.status("Material Reviewer가 자료를 검토합니다...", expanded=True)
            review = review_materials_for(
                result, [(f.name, f.getvalue()) for f in files], progress_callback=status.write,
                api_key=api_key or None, chat_model=chat_model, settings=settings,
            )
            if review.errors:
                status.update(label="자료 검토에 실패했습니다.", state="error")
                for error in review.errors:
                    st.error(error)
            else:
                status.update(label=f"자료 검토 완료 · 변경안 {len(review.findings)}건", state="complete", expanded=False)
                st.session_state[_pending_key(result)] = pending = (signature, review)
        if not pending or pending[0] != signature:
            return
        review = pending[1]
        if review.rejected:
            st.caption(f"도구 결과로 근거를 확인하지 못한 변경안 {review.rejected}건은 제외했습니다.")
        for note in review.notes:
            st.info(note)
        if not review.findings:
            st.info("자료에서 채울 수 있는 미확인 항목을 찾지 못했습니다.")
            return
        selected = []
        for index, finding in enumerate(review.findings):
            digest = sha256(finding.model_dump_json().encode()).hexdigest()[:10]
            label = f"{finding.task_id} · {CHECKLIST_BY_KEY[finding.checklist_key].label} · {finding.status}"
            if st.checkbox(label, value=True, key=f"material-{rid}-{index}-{digest}"):
                selected.append(finding)
            st.text(finding.detail)
            extra = f" · 추가 확인: {finding.missing}" if finding.missing else ""
            st.caption(f"출처 {finding.source_file} · {finding.location} · 확인한 글자: {', '.join(finding.observed)}{extra}")
        if st.button("선택한 내용 반영", type="primary", disabled=not selected, key=f"materials-apply-{rid}"):
            status = st.status("자료 내용을 분석서에 반영하고 질문을 다시 계산합니다...", expanded=True)
            updated = apply_material_findings(
                result, selected, progress_callback=lambda step: status.write(f"✓ {step_labels.get(step, step)}"),
                api_key=api_key or None, chat_model=chat_model, settings=settings,
            )
            if updated.status == PipelineStatus.FAILED:
                status.update(label="자료 반영에 실패했습니다.", state="error")
                for error in updated.errors:
                    st.error(error)
                return
            st.session_state.pipeline_result = updated.model_copy(
                update={"agent_metrics": [*updated.agent_metrics, *review.agent_metrics]}
            )
            del st.session_state[_pending_key(result)]
            st.rerun()
