"""Streamlit presentation layer for Meeting Insight Agent."""

from __future__ import annotations

import logging
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import streamlit as st
from openai import OpenAI

from meeting_agent.workfile_ui import show_restore, show_continuation
from meeting_agent.material_ui import show_material_review
from meeting_agent.interview_bundle import prepare_interviews

from meeting_agent.config import CHAT_MODELS, Settings
from meeting_agent.errors import PublishError
from meeting_agent.integrations.notion import publish_report
from meeting_agent.followup import Followup, task_followups
from meeting_agent.glossary import format_glossary, glossary_candidates, parse_glossary
from meeting_agent.errors import ConfigurationError, InputValidationError
from meeting_agent.workflows.input_validation import MAX_FILE_BYTES
from meeting_agent.dev_checklist import DONE_STATUSES
from meeting_agent.renderer import render_rpa_task_section, rpa_overview_rows
from meeting_agent.schemas import (
    AcceptedChange,
    MeetingReport,
    PipelineResult,
    PipelineStatus,
    QuestionPriority,
    ReportTemplate,
    RpaBusinessAnalysisBatch,
)
from meeting_agent.service import (
    continue_rpa_analysis,
    force_publish_to_notion,
    normalize_task_names,
    run_meeting_agent,
    run_transcript_agent,
)
from meeting_agent.transcript_input import decode_transcript_file


STEP_LABELS = {
    "started": "분석 준비",
    "input_validated": "입력 검증 완료",
    "transcribed": "음성 전사 완료",
    "transcript_validated": "전사문 검증 완료",
    "classified": "회의 유형 분류 완료",
    "rpa_tasks_segmented": "RPA 과제 구간 분리 완료",
    "report_generated": "회의록 생성 완료",
    "report_revised": "회의록 자동 수정 완료",
    "report_validated": "회의록 검증 완료",
    "rpa_reviewed": "RPA 누락사항 검토 완료",
    "awaiting_user_input": "사용자 추가 답변 대기",
    "rpa_resume_started": "RPA 분석 이어서 실행",
    "rpa_answers_applied": "추가 답변·자료 반영 완료",
    "rpa_revision_requested": "Reviewer 자동 수정 요청",
    "rpa_review_accepted_with_warning": "미확인 항목을 경고로 전환",
    "report_rendered": "Markdown 생성 완료",
    "published": "Notion 게시 완료",
    "completed": "분석 완료",
    "completed_with_warning": "경고와 함께 분석 완료",
}

MEETING_TYPE_LABELS = {
    "project": "프로젝트 진행 회의",
    "decision": "의사결정 회의",
    "status": "현황 공유 회의",
    "brainstorming": "아이디어 회의",
    "interview": "인터뷰·면담",
    "other": "기타",
}

REPORT_TEMPLATE_LABELS = {
    "기본 회의록": ReportTemplate.MEETING,
    "RPA 업무분석": ReportTemplate.RPA_BUSINESS_ANALYSIS,
}

QUESTION_PRIORITY_LABELS = {
    QuestionPriority.BLOCKING: "필수",
    QuestionPriority.IMPORTANT: "중요",
    QuestionPriority.OPTIONAL: "선택",
}

# Follow-up rows the analyst has to act on come first; confirmed facts are grouped last.
FACT_CATEGORY = "근거가 있는 내용"
FOLLOWUP_ORDER = (
    "우선 질문",
    "충돌 확인",
    "근거 확인 필요",
    "현업 확인 필요",
    "요청할 자료",
    "답변 발견",
    "변경",
    "충돌",
    "추가",
    "현업 답변",
)


def _followup_rank(row: Followup) -> int:
    return FOLLOWUP_ORDER.index(row.category) if row.category in FOLLOWUP_ORDER else len(FOLLOWUP_ORDER)


def _init_session() -> None:
    st.session_state.setdefault("pipeline_result", None)


def _save_upload(uploaded_file: object, upload_dir: Path) -> Path:
    upload_dir.mkdir(parents=True, exist_ok=True)
    extension = Path(uploaded_file.name).suffix.lower()
    target = upload_dir / f"{uuid4()}{extension}"
    target.write_bytes(uploaded_file.getvalue())
    return target


def _notion_export(result: PipelineResult, settings: Settings, markdown: str, *, followup: bool) -> None:
    label = "선택 항목" if followup else "보고서"
    digest = sha256(markdown.encode()).hexdigest()
    key = f"export-{result.request_id}-{label}-{digest}"
    published = st.session_state.get(key) if followup else result.notion_page_url
    if published:
        st.link_button(f"Notion에서 {label} 보기", published)
        return
    confirmed = True
    if result.notion_publish_blocked and markdown:
        confirmed = st.checkbox(f"미확인 항목을 검토했으며 {label} 초안을 게시합니다.", key=key + "-confirm")
    if not settings.notion_available:
        st.caption("Notion에 저장하려면 사이드바의 ‘Notion 연결’에 토큰과 부모 페이지 URL을 입력하세요.")
    if not st.button(f"{label} Notion에 저장", key=key + "-publish",
                     disabled=not (markdown and settings.notion_available and confirmed)):
        return
    with st.spinner("Notion 페이지를 만드는 중입니다..."):
        if result.notion_publish_blocked and not followup:
            updated = force_publish_to_notion(result, settings=settings)
            if not updated.notion_page_url:
                st.error(" ".join(updated.errors))
                return
            st.session_state.pipeline_result = updated
        else:
            try:
                url = publish_report(markdown, settings)
            except PublishError as exc:
                st.error(str(exc))
                return
            if followup:
                st.session_state[key] = url
            else:
                st.session_state.pipeline_result = result.model_copy(update={"notion_page_url": url})
    st.rerun()


def _show_followups(result: PipelineResult, settings: Settings) -> None:
    batch = result.rpa_task_batch
    if not batch:
        return
    st.caption(
        "현업에 다시 물어볼 질문과 요청할 자료를 과제별로 정리했습니다. 체크한 항목만 "
        "‘선택 항목 다운로드’에 포함되며, 질문 문구는 펼쳐서 수정할 수 있습니다."
    )
    hints = result.task_name_hints
    matched = {t.matched_hint for t in batch.tasks if t.matched_hint}
    if hints:
        linked_col, found_col, missing_col = st.columns(3)
        for column, label, names in (
            (linked_col, "입력한 과제명과 연결", [name for name in hints if name in matched]),
            (found_col, "추가로 발견한 과제", [t.task_name for t in batch.tasks if not t.matched_hint]),
            (missing_col, "인터뷰에서 확인되지 않은 과제명", [name for name in hints if name not in matched]),
        ):
            column.markdown(f"**{label}**  \n" + (" · ".join(names) or "없음"))
    if not batch.tasks:
        for quote in batch.ambiguous_excerpts:
            st.caption("분류 확인 필요")
            st.text(quote)
    draft = []
    saved = st.session_state.setdefault("followup-edits-" + result.request_id, {})
    sections = []
    shared_questions = {}
    for task in batch.tasks:
        title = f"{task.task_id} · {task.task_name}"
        rows = task_followups(result, task.task_id)
        sections.append((task.task_id, title, rows))
        for row in rows:
            if row.key.startswith("question:"):
                shared_questions.setdefault(" ".join(row.text.split()), []).append((task.task_id, row))
    common = {}
    for text, entries in shared_questions.items():
        ids = tuple(dict.fromkeys(task_id for task_id, _ in entries))
        if len(ids) < 2:
            continue
        for task_id, _, rows in sections:
            rows[:] = [r for r in rows if (task_id, r) not in entries]
        reasons = [f"{tid} · {row.reason}" for tid, row in entries if row.reason]
        category = "우선 질문" if any(row.category == "우선 질문" for _, row in entries) else "현업 확인 필요"
        topic = next((row.topic for _, row in entries if row.topic), "")
        common.setdefault(ids, []).append(Followup("question:" + text, category, text, " / ".join(reasons), topic=topic))
    for ids, rows in common.items():
        sections.append(("-".join(ids), "공통 질문 · " + ", ".join(ids), rows))
    for section_id, title, rows in sections:
        lines = []
        retained = st.session_state.setdefault(f"followup-materials-{result.request_id}-{section_id}", {})
        active_keys = {row.key for row in rows}
        rows.extend(row for key, row in retained.items() if key not in active_keys)
        facts = [row for row in rows if row.category == FACT_CATEGORY]
        actions = sorted((row for row in rows if row.category != FACT_CATEGORY), key=_followup_rank)
        counts = {}
        for row in actions:
            counts[row.category] = counts.get(row.category, 0) + 1
        st.subheader(title)
        st.caption(" · ".join(f"{name} {count}건" for name, count in counts.items()) or "현업에 확인할 항목이 없습니다.")

        def include(row: Followup, key: str, text: str) -> None:
            selected = st.checkbox("전달 초안에 포함", saved.get(key, (True, None))[0], key=key + "-include")
            saved[key] = (selected, text if text != row.text else None)
            if row.key.startswith("request:") and text != row.text:
                retained[row.key] = row
            if selected:
                origin = " · 분석가 편집" if text != row.text else ""
                topic = f" · {row.topic}" if row.topic else ""
                lines.append(f"- [{row.category}{topic}{origin}] {text}")

        for row in actions:
            key = f"{result.request_id}-{section_id}-{row.key}"
            edited = saved.get(key, (True, None))[1]
            with st.expander(" · ".join(part for part in (row.category, row.topic, edited or row.text) if part)):
                for quote in row.quotes:
                    st.text(quote)
                if row.reason:
                    st.caption(row.reason)
                text = row.text
                if not row.key.startswith(("fact:", "answer:")):
                    text = st.text_area("전달 문구", edited or text, key=key + "-text")
                include(row, key, text)
        if facts:
            # Nested expanders are not allowed, so each fact is a compact block in one expander.
            with st.expander(f"{FACT_CATEGORY} {len(facts)}건 · 원문 인용과 함께 보기"):
                for row in facts:
                    key = f"{result.request_id}-{section_id}-{row.key}"
                    st.markdown(f"**{row.text}**")
                    if row.reason:
                        st.caption(row.reason)
                    for quote in row.quotes:
                        st.text(quote)
                    include(row, key, row.text)
        if lines:
            draft.append("## " + title + "\n\n" + "\n".join(lines))
    markdown = "# RPA 과제별 후속 정리\n\n" + "\n\n".join(draft) if draft else ""
    st.download_button("선택 항목 다운로드", markdown, file_name="rpa-followup.md",
                       mime="text/markdown", disabled=not draft)
    _notion_export(result, settings, markdown, followup=True)


def _result_name(result: PipelineResult) -> str:
    if result.report_template == ReportTemplate.RPA_BUSINESS_ANALYSIS:
        return "RPA 업무분석서"
    return "회의록"


def _rpa_batch(result: PipelineResult) -> RpaBusinessAnalysisBatch | None:
    if result.imported_draft or not isinstance(result.report, RpaBusinessAnalysisBatch):
        return None
    return result.report


def _show_result_summary(result: PipelineResult) -> bool:
    """Show status, warnings and a one-screen overview; False when the run failed."""

    if result.status == PipelineStatus.FAILED:
        for message in result.errors:
            st.error(message)
        return False

    result_name = _result_name(result)
    warnings = "".join(f"\n- {warning}" for warning in result.warnings)
    if result.status == PipelineStatus.NEEDS_INPUT:
        st.info(f"{result_name} 초안을 만들었습니다. 아래 질문에 답하면 초안에 반영합니다.{warnings}")
    elif result.status == PipelineStatus.COMPLETED and not warnings:
        st.success(f"{result_name} 생성이 완료되었습니다.")
    else:
        st.warning(f"{result_name}가 생성되었지만 확인할 경고가 있습니다.{warnings}")
    for error in result.errors:
        st.error(error)

    batch = _rpa_batch(result)
    if batch:
        rows = rpa_overview_rows(batch)
        for row in rows:
            group = f"{row['ID']} · {row['과제명']}"
            row["근거 확인 필요"] = sum(
                1 for item in result.evidence if item.group == group and item.citation is None
            )
        st.dataframe(rows, hide_index=True, width="stretch")
        if batch.shared_context:
            st.caption("공통 맥락 · " + " / ".join(batch.shared_context))
    elif result.classification and result.report_template == ReportTemplate.MEETING:
        meeting_type = result.classification.meeting_type.value
        label = MEETING_TYPE_LABELS.get(meeting_type, meeting_type)
        confidence = f"신뢰도 {result.classification.confidence:.0%} · {result.classification.reason}"
        if isinstance(result.report, MeetingReport) and not result.imported_draft:
            _show_meeting_overview(result.report)
            st.caption(f"회의 유형 {label} · {confidence}")
        else:
            st.metric("회의 유형", label)
            st.caption(confidence)
    return True


def _show_meeting_overview(report: MeetingReport) -> None:
    """Counts an organizer acts on right after the meeting: who owns what, and by when."""

    items = report.action_items
    no_owner = sum(item.owner == "미정" for item in items)
    no_due = sum(item.due_date == "미정" for item in items)
    columns = st.columns(4)
    columns[0].metric("결정사항", len(report.decisions))
    columns[1].metric("Action Item", len(items))
    columns[2].metric("담당·기한 미정", f"{no_owner} · {no_due}", help="담당자 미정 건수 · 기한 미정 건수")
    columns[3].metric("미해결 질문", len(report.open_questions))
    if no_owner or no_due:
        pending = [item.task for item in items if "미정" in (item.owner, item.due_date)]
        st.warning("담당자나 기한을 정해야 하는 Action Item — " + " / ".join(pending))


def _show_accepted_changes(changes: list[AcceptedChange]) -> None:
    for item in changes:
        with st.expander(f"후속 인터뷰 · {item.change.task} · {item.change.kind}"):
            st.write(item.change.summary)
            if item.change.previous_quote:
                st.text("이전 초안 · " + item.change.previous_quote)
            st.text(item.source_label + " · " + item.change.quote)


def _show_evidence(result: PipelineResult, groups: list[str] | None = None) -> None:
    for group in groups or dict.fromkeys(item.group for item in result.evidence):
        rows = [item for item in result.evidence if item.group == group]
        if not rows:
            continue
        missing = [item.label for item in rows if item.citation is None]
        if missing:
            st.warning(f"근거 확인 필요 — {', '.join(missing)}")
        title = "근거 보기" if groups else f"{group} · 근거 보기"
        with st.expander(f"{title} ({len(rows)}건)"):
            for item in rows:
                st.markdown(f"**{item.label}** · {item.claim}")
                if item.citation:
                    source = item.citation.source
                    st.caption(result.transcript_source_label(item.citation.quote) if source == "transcript" else f"보충 답변 · {source}")
                    st.text(item.citation.quote)
                else:
                    st.caption("근거 확인 필요")


def _show_glossary(result: PipelineResult) -> None:
    """Let the analyst confirm term readings once, for every later interview and review."""

    candidates = glossary_candidates(result)
    if not result.glossary and not candidates:
        return
    label = f"용어집 · 저장 {len(result.glossary)}개" + (f" · 새 후보 {len(candidates)}개" if candidates else "")
    with st.expander(label, expanded=bool(candidates) and not result.glossary):
        st.caption(
            "분석 중 해석한 용어를 후보로 채워 두었습니다. `원문 표현 = 표준 용어` 형식으로 확인·수정해 저장하면 "
            "다음 인터뷰 자료의 음성 전사, 변경점 비교, 답변 반영에 힌트로 쓰고 작업 파일에도 저장합니다."
        )
        text = st.text_area(
            "용어집",
            format_glossary({**result.glossary, **candidates}),
            height=160,
            key=f"glossary-{result.request_id}",
            label_visibility="collapsed",
        )
        if st.button("용어집 저장", key=f"glossary-save-{result.request_id}"):
            st.session_state.pipeline_result = result.model_copy(update={"glossary": parse_glossary(text)})
            st.rerun()


def _show_rpa_tasks(result: PipelineResult, batch: RpaBusinessAnalysisBatch) -> None:
    """One tab per task so the analyst reads a task with its evidence beside it."""

    st.caption("과제를 선택해 분석서와 원문 근거를 함께 확인하세요. 다운로드와 Notion 저장은 전체 과제를 한 문서로 만듭니다.")
    labels = [f"{s.task_id} · {s.task_name}" for s in batch.task_segments]
    known = set()
    for tab, segment, report, label in zip(st.tabs(labels), batch.task_segments, batch.reports, labels, strict=True):
        names = {segment.task_id, segment.task_name}
        known |= names
        with tab:
            st.markdown(render_rpa_task_section(report, level=3, heading=""))
            _show_evidence(result, [label])
            _show_accepted_changes([c for c in result.accepted_changes if c.change.task in names])
    _show_accepted_changes([c for c in result.accepted_changes if c.change.task not in known])


def _show_result_tabs(result: PipelineResult, settings: Settings) -> None:
    result_name = _result_name(result)
    batch = _rpa_batch(result)
    if result.rpa_task_batch:
        report_tab, followup_tab, transcript_tab, metadata_tab = st.tabs(
            [f"과제별 {result_name}", "현업 확인 정리", "전사문", "실행 정보"]
        )
        with followup_tab:
            _show_followups(result, settings)
    else:
        report_tab, transcript_tab, metadata_tab = st.tabs([result_name, "전사문", "실행 정보"])
    with report_tab:
        if result.report_markdown:
            if result.imported_draft:
                st.caption("이전 분석 초안에서 가져온 문서")
            if batch:
                _show_rpa_tasks(result, batch)
            else:
                st.markdown(result.export_markdown)
                _show_accepted_changes(result.accepted_changes)
                _show_evidence(result)
            filename = (
                "rpa-business-analysis.md"
                if result.report_template == ReportTemplate.RPA_BUSINESS_ANALYSIS
                else "meeting-report.md"
            )
            if result.report:
                safe_title = "".join(
                    char
                    for char in result.report.title
                    if char.isalnum() or char in "-_ "
                ).strip()
                if safe_title:
                    filename = f"{safe_title}.md"
            st.download_button(
                "Markdown 다운로드",
                data=result.export_markdown,
                file_name=filename,
                mime="text/markdown",
                use_container_width=True,
            )
        else:
            st.info("표시할 회의록이 없습니다.")

        if result.report_markdown:
            _notion_export(result, settings, result.export_markdown, followup=False)

    with transcript_tab:
        st.text_area(
            "전사문",
            result.transcript or "전사문이 없습니다.",
            height=320,
            disabled=True,
        )

    with metadata_tab:
        if result.agent_metrics:
            total_duration = sum(metric.duration_ms for metric in result.agent_metrics)
            total_tokens = sum(metric.total_tokens for metric in result.agent_metrics)
            st.caption(
                f"Agent 호출 {len(result.agent_metrics)}회 · 누적 {total_duration / 1000:.1f}초 · "
                f"총 토큰 {total_tokens:,} · 요청 ID {result.request_id}"
            )
            st.dataframe(
                [
                    {
                        "Agent": metric.agent_name,
                        "모델": metric.model,
                        "소요(초)": round(metric.duration_ms / 1000, 1),
                        "입력 토큰": metric.input_tokens,
                        "출력 토큰": metric.output_tokens,
                    }
                    for metric in result.agent_metrics
                ],
                hide_index=True,
                width="stretch",
            )
        with st.expander("원본 실행 데이터"):
            st.json(
                {
                    "request_id": result.request_id,
                    "status": result.status.value,
                    "report_template": result.report_template.value,
                    "input_mode": result.input_mode.value,
                    "meeting_type": (
                        result.classification.meeting_type.value
                        if result.classification
                        else None
                    ),
                    "notion_page_url": result.notion_page_url,
                    "clarification_round": result.clarification_round,
                    "notion_publish_blocked": result.notion_publish_blocked,
                    "notion_publish_overridden": result.notion_publish_overridden,
                    "agent_metrics": [
                        metric.model_dump(mode="json") for metric in result.agent_metrics
                    ],
                    "rpa_review": (
                        result.rpa_review.model_dump(mode="json")
                        if result.rpa_review
                        else None
                    ),
                    "rpa_tasks": (
                        [
                            task.model_dump(mode="json")
                            for task in result.rpa_task_batch.tasks
                        ]
                        if result.rpa_task_batch
                        else None
                    ),
                    "warnings": result.warnings,
                    "errors": result.errors,
                }
            )


def _show_rpa_clarification_form(
    result: PipelineResult,
) -> tuple[bool, bool, dict[str, str]]:
    review = result.rpa_review
    if result.status != PipelineStatus.NEEDS_INPUT or not review:
        return False, False, {}

    st.subheader("현업 확인 질문")
    score_col, round_col = st.columns(2)
    batch = _rpa_batch(result)
    checklists = [item for report in (batch.reports if batch else []) for item in report.dev_checklist]
    if checklists:
        done = sum(item.status in DONE_STATUSES for item in checklists)
        score_col.metric("개발 준비도", f"{done}/{len(checklists)}", help="개발 착수 체크리스트 중 확인됨·해당 없음 항목 수 (전체 과제 합계)")
    else:
        score_col.metric("업무분석 완성도", f"{review.completeness_score}점")
    round_col.metric("추가 확인 단계", f"{result.clarification_round + 1}차")
    st.write(review.summary)
    st.caption(
        "한 번에 영향이 큰 질문만 최대 5개 표시합니다. 모르는 항목은 비워 두거나 "
        "‘미정으로 계속’을 선택할 수 있습니다."
    )

    answers: dict[str, str] = {}
    deferred = []
    task_names = {
        task.task_id: task.task_name
        for task in (result.rpa_task_batch.tasks if result.rpa_task_batch else [])
    }
    groups = {}
    for question in review.questions:
        groups.setdefault(question.question.strip(), []).append(question)
    with st.form(f"rpa-clarification-{result.request_id}-{result.clarification_round}"):
        for index, (prompt, questions) in enumerate(groups.items(), start=1):
            question = questions[0]
            priority = QUESTION_PRIORITY_LABELS.get(question.priority, question.priority.value)
            st.markdown(f"**{index}. [{priority}] {prompt}**")
            for q in questions:
                st.caption(f"{task_names.get(q.task_id, 'RPA 과제')} · {q.reason}")
            fields = [q.field for q in questions]
            if len(fields) > 1:
                fields = st.multiselect("답변을 적용할 과제", fields, default=fields[:1],
                                        format_func=lambda k: task_names.get(k.partition(".")[0], k),
                                        key=f"targets-{result.request_id}-{question.field}")
            hold = st.checkbox("현업 확인 필요", key=f"hold-{result.request_id}-{question.field}")
            if hold:
                deferred.extend(fields)
            answer = st.text_area(
                f"답변 {index}", placeholder=question.example_answer or "확인된 사실만 입력해 주세요.",
                key=f"rpa-answer-{result.request_id}-{result.clarification_round}-{question.field}",
                label_visibility="collapsed",
            )
            answers.update(dict.fromkeys(fields, answer))

        submit_col, unknown_col = st.columns(2)
        apply_answers = submit_col.form_submit_button(
            "답변 반영 후 재검토",
            type="primary",
            use_container_width=True,
        )
        proceed_unknowns = unknown_col.form_submit_button(
            "미정으로 계속",
            use_container_width=True,
        )

    cleaned = {
        field: answer.strip() for field, answer in answers.items() if answer.strip()
    }
    if apply_answers or proceed_unknowns:
        st.session_state["defer-" + result.request_id] = deferred
    return apply_answers, proceed_unknowns, {k:v for k,v in cleaned.items() if k not in deferred}


def main() -> None:
    st.set_page_config(
        page_title="Meeting Insight Agent", page_icon="📝", layout="wide"
    )
    _init_session()
    settings = Settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO)
    )

    st.title("Meeting Insight Agent")
    st.write("회의 음성 또는 기존 전사문을 선택한 양식에 맞는 분석 문서로 변환합니다.")
    st.info(
        "분석 결과는 현재 세션에서만 보관합니다. 업로드한 음성과 전사문은 분석을 위해 OpenAI API로 전송됩니다. "
        "실제 민감 회의 대신 비식별화된 파일로 먼저 시험해 주세요."
    )

    with st.sidebar:
        st.header("API 설정")
        env_key_available = bool(
            settings.openai_api_key
            and settings.openai_api_key.get_secret_value().strip()
        )
        api_key = st.text_input(
            "OpenAI API 키",
            type="password",
            placeholder="sk-...",
            help="입력값은 현재 Streamlit 세션의 메모리에서만 사용되며 파일에 저장하지 않습니다.",
        )
        if env_key_available and not api_key:
            st.caption("`.env`에 설정된 API 키를 사용합니다.")
        else:
            st.caption("API 키는 코드·로그·결과 파일에 기록하지 않습니다.")

        with st.expander("모델 설정"):
            configured_model = settings.openai_chat_model.strip()
            chat_model = st.selectbox(
                "분석 모델",
                CHAT_MODELS,
                index=CHAT_MODELS.index(configured_model) if configured_model in CHAT_MODELS else 0,
            )
            transcribe_model = st.text_input(
                "음성 전사 모델", value=settings.openai_transcribe_model
            )

        with st.expander("Notion 연결", expanded=False):
            notion_token = st.text_input(
                "Notion Integration Token",
                type="password",
                placeholder="ntn_...",
                key="notion_token_input",
                help="현재 Streamlit 세션에서만 사용하며 파일에 저장하지 않습니다.",
            )
            notion_parent_page = st.text_input(
                "부모 Notion 페이지 URL",
                placeholder="https://www.notion.so/...",
                key="notion_parent_page_input",
                help="생성된 Markdown 페이지가 이 페이지 아래에 추가됩니다.",
            )
            session_notion_entered = bool(
                notion_token.strip() or notion_parent_page.strip()
            )
            notion_input_error: str | None = None
            if session_notion_entered:
                try:
                    notion_settings = settings.with_session_notion(
                        notion_token,
                        notion_parent_page,
                    )
                except ConfigurationError as exc:
                    notion_settings = settings.with_session_notion(notion_token, "")
                    notion_input_error = str(exc)
            else:
                notion_settings = settings

            if notion_input_error and notion_parent_page.strip():
                st.warning(notion_input_error)
            elif notion_settings.notion_available and session_notion_entered:
                st.success("Notion 게시 준비가 완료되었습니다.")

            if st.button("Notion 입력 지우기", use_container_width=True):
                for key in (
                    "notion_token_input",
                    "notion_parent_page_input",
                ):
                    st.session_state.pop(key, None)
                st.rerun()

            if settings.notion_available and not session_notion_entered:
                st.caption("화면 입력이 없어 `.env`의 Notion 설정을 사용합니다.")
            else:
                st.caption(
                    "Token과 페이지 URL은 코드·로그·결과 파일에 기록하지 않습니다."
                )

        publish_to_notion = st.checkbox(
            "Notion에 게시",
            value=False,
            disabled=not notion_settings.notion_available,
            help=(
                "Notion Token과 부모 페이지 URL을 입력해 주세요."
                if not notion_settings.notion_available
                else "회의록 Markdown으로 새 하위 페이지를 생성합니다."
            ),
        )

    show_restore()
    st.subheader("결과 양식")
    selected_template_label = st.selectbox(
        "생성할 문서 양식",
        options=list(REPORT_TEMPLATE_LABELS),
        help="RPA 업무분석은 일반적인 업무분석 틀만 사용하며 별도 참고 링크의 내용은 읽지 않습니다.",
    )
    report_template = REPORT_TEMPLATE_LABELS[selected_template_label]
    if report_template == ReportTemplate.RPA_BUSINESS_ANALYSIS:
        st.caption(
            "업무 기본정보, AS-IS 단계, 입출력 데이터, 규칙·예외, 자동화 범위, "
            "기대효과, 보안·리스크와 후속조치를 생성합니다. 여러 과제가 설명되면 "
            "등장 순서대로 자동 분리하여 각각 분석합니다."
        )
    else:
        st.caption(
            "회의 개요, 안건, 결정사항, Action Item, 리스크와 미해결 질문을 생성합니다."
        )

    st.subheader("입력 자료")
    input_method = st.radio(
        "입력 방식",
        options=["음성 파일", "전사문 파일", "직접 붙여넣기", "여러 인터뷰 취합"],
        horizontal=True,
        help="전사문을 사용하면 음성 전사 단계를 건너뛰어 더 빠르게 분석합니다.",
    )

    audio_file = None
    transcript_file = None
    transcript_text = ""
    if input_method == "음성 파일":
        audio_file = st.file_uploader(
            "회의 음성 파일",
            type=["mp3", "wav", "m4a", "mp4", "webm"],
            help="최대 50MB의 녹음 파일을 사용하세요. 25MB 초과 파일은 자동 분할해 전사합니다.",
        )
        audio_too_large = bool(audio_file and audio_file.size > MAX_FILE_BYTES)
        if audio_too_large:
            st.error("음성 파일은 최대 50MB까지 업로드할 수 있습니다.")
        elif audio_file:
            st.caption(f"선택한 파일 크기: {audio_file.size / 1024 / 1024:.1f}MB")
        can_analyze = audio_file is not None and not audio_too_large
    elif input_method == "전사문 파일":
        transcript_file = st.file_uploader(
            "전사문 파일",
            type=["txt", "md"],
            help="UTF-8 또는 CP949로 저장된 2MB 이하의 txt, md 파일을 사용하세요.",
        )
        can_analyze = transcript_file is not None
        st.caption("음성 전사 비용 없이 업로드한 텍스트부터 바로 분석합니다.")
    elif input_method == "여러 인터뷰 취합":
        uploads = st.file_uploader("인터뷰 자료", accept_multiple_files=True,
                                   type=["mp3", "wav", "m4a", "mp4", "webm", "txt", "md"],
                                   help="음성과 전사문을 함께 선택하세요. 음성 파일만 전사합니다.")
        dates = [st.date_input(f"{i}. {f.name} · 인터뷰 날짜 (선택)", value=None,
                               key=f"interview-date-{f.file_id}") for i, f in enumerate(uploads, 1)]
        can_analyze = bool(uploads)
    else:
        transcript_text = st.text_area(
            "전사문 붙여넣기",
            height=260,
            placeholder="회의 또는 업무 인터뷰 전사문을 여기에 붙여 넣으세요.",
        )
        can_analyze = bool(transcript_text.strip())
        st.caption("붙여넣은 전사문은 별도 파일로 저장하지 않습니다.")

    previous = st.session_state.pipeline_result
    with st.expander("용어집 (선택)", expanded=False):
        st.caption(
            "보통 첫 분석 뒤 결과 화면에서 저장합니다. 이미 아는 시스템명·업무 용어가 있으면 "
            "`원문 표현 = 표준 용어` 형식으로 한 줄에 하나씩 적으세요. 음성 전사와 분석에서 해석 힌트로만 씁니다."
        )
        glossary_text = st.text_area(
            "용어집 입력",
            format_glossary(previous.glossary) if previous else "",
            placeholder="이알피 = ERP\n씨에스브이 = CSV",
            label_visibility="collapsed",
        )
    glossary = parse_glossary(glossary_text)

    task_name_hints = []
    if report_template == ReportTemplate.RPA_BUSINESS_ANALYSIS:
        names = st.text_area("과제명 (선택)", placeholder="거래내역 다운로드\n거래내역 대사",
                             help="알고 있는 과제만 한 줄에 하나씩 입력하세요.")
        task_name_hints = normalize_task_names(names.splitlines())
        if len(task_name_hints) > settings.max_rpa_tasks:
            st.error(f"과제명을 {settings.max_rpa_tasks}개 이하로 줄여 주세요.")
            can_analyze = False

    analyze = st.button(
        "분석 시작",
        type="primary",
        disabled=not can_analyze,
        use_container_width=True,
    )

    if analyze:
        if not api_key.strip() and not env_key_available:
            st.error("왼쪽 API 설정에서 OpenAI API 키를 입력해 주세요.")
        else:
            temp_path: Path | None = None
            status_box = st.status("분석을 시작합니다...", expanded=True)

            def progress(step: str) -> None:
                status_box.write(f"✓ {STEP_LABELS.get(step, step)}")

            try:
                if input_method == "음성 파일" and audio_file is not None:
                    temp_path = _save_upload(audio_file, settings.upload_dir)
                    result = run_meeting_agent(
                        str(temp_path),
                        audio_file.name,
                        publish_to_notion,
                        progress_callback=progress,
                        api_key=api_key or None,
                        chat_model=chat_model,
                        transcribe_model=transcribe_model,
                        report_template=report_template,
                        task_name_hints=task_name_hints,
                        glossary=glossary,
                        settings=notion_settings,
                    )
                else:
                    sources = []
                    if input_method == "여러 인터뷰 취합":
                        provided_transcript, sources = prepare_interviews(
                            [(f.name, day, f.getvalue()) for f, day in zip(uploads, dates, strict=True)],
                            OpenAI(api_key=settings.resolve_openai_api_key(api_key or None)),
                            settings.resolve_transcribe_model(transcribe_model),
                            settings.min_transcript_length, status_box.write, glossary,
                        )
                    elif input_method == "전사문 파일" and transcript_file is not None:
                        provided_transcript = decode_transcript_file(
                            transcript_file.getvalue(), transcript_file.name
                        )
                    else:
                        provided_transcript = transcript_text.strip()
                    result = run_transcript_agent(
                        provided_transcript,
                        publish_to_notion,
                        progress_callback=progress,
                        api_key=api_key or None,
                        chat_model=chat_model,
                        report_template=report_template,
                        task_name_hints=task_name_hints,
                        glossary=glossary,
                        settings=notion_settings,
                    )
                    result.interview_sources = sources
                st.session_state.pipeline_result = result
                final_state = (
                    "complete" if result.status != PipelineStatus.FAILED else "error"
                )
                final_label = (
                    "추가 정보가 필요합니다."
                    if result.status == PipelineStatus.NEEDS_INPUT
                    else "분석이 완료되었습니다."
                )
                status_box.update(
                    label=final_label
                    if final_state == "complete"
                    else "분석에 실패했습니다.",
                    state=final_state,
                    expanded=final_state == "error",
                )
            except InputValidationError as exc:
                st.error(str(exc))
                status_box.update(label="전사문 파일 확인 필요", state="error")
            except OSError:
                st.error("업로드 파일을 읽거나 임시 저장하지 못했습니다.")
                status_box.update(label="파일 저장 실패", state="error")
            finally:
                if temp_path and temp_path.exists():
                    try:
                        temp_path.unlink()
                    except OSError:
                        logging.getLogger(__name__).warning(
                            "temporary_upload_cleanup_failed"
                        )

    result = st.session_state.pipeline_result
    if result:
        st.divider()
        st.subheader("분석 결과")
        st.info("분석 결과는 앱에 자동 저장되지 않습니다. 세션이 끝나거나 새 분석으로 결과를 교체하기 전에 .md 파일로 다운로드하거나 Notion에 저장하세요.")
        succeeded = _show_result_summary(result)

        # The analyst's next actions sit directly under the overview, before the long tabs.
        apply_answers, proceed_unknowns, answers = _show_rpa_clarification_form(result)
        assignments = {}
        apply_assignment = False
        if result.rpa_task_batch and result.rpa_task_batch.tasks and result.rpa_task_batch.ambiguous_excerpts:
            with st.form("assign-" + result.request_id):
                st.subheader("분류 확인 필요")
                st.caption("어느 과제의 발언인지 판단하지 못한 원문입니다. 대상 과제를 고르면 해당 과제 분석에 반영합니다.")
                names = {s.task_id: s.task_name for s in result.rpa_task_batch.tasks}
                for quote in result.rpa_task_batch.ambiguous_excerpts:
                    st.text(quote)
                    target = st.selectbox("대상 과제", ["", *names], format_func=lambda k: names.get(k, "보류"),
                                          key=f"{result.request_id}-assign-{quote}")
                    if target:
                        assignments[quote] = target
                apply_assignment = st.form_submit_button("선택한 과제에 반영")
        if succeeded:
            _show_result_tabs(result, notion_settings)
            _show_glossary(result)
            show_material_review(result, notion_settings, api_key, chat_model, STEP_LABELS)
        show_continuation(result, settings, api_key, chat_model, transcribe_model)
        deferred = st.session_state.get("defer-" + result.request_id, [])
        if apply_answers or proceed_unknowns or (apply_assignment and assignments):
            if not api_key.strip() and not env_key_available:
                st.error("왼쪽 API 설정에서 OpenAI API 키를 입력해 주세요.")
            elif apply_answers and not answers and not deferred:
                st.warning(
                    "답변을 하나 이상 입력하거나 ‘미정으로 계속’을 선택해 주세요."
                )
            else:
                status_box = st.status("추가 답변을 반영합니다...", expanded=True)

                def resume_progress(step: str) -> None:
                    status_box.write(f"✓ {STEP_LABELS.get(step, step)}")

                updated = continue_rpa_analysis(
                    result,
                    {} if apply_assignment else answers,
                    proceed_with_unknowns=proceed_unknowns,
                    deferred_fields=deferred,
                    assignments=assignments if apply_assignment else None,
                    progress_callback=resume_progress,
                    api_key=api_key or None,
                    chat_model=chat_model,
                    settings=notion_settings,
                )
                if updated.status == PipelineStatus.FAILED:
                    for error in updated.errors:
                        st.error(error)
                    status_box.update(label="추가 답변 반영 실패", state="error")
                    return
                st.session_state.pipeline_result = updated
                state = (
                    "error" if updated.status == PipelineStatus.FAILED else "complete"
                )
                status_box.update(
                    label=(
                        "추가 답변 반영에 실패했습니다."
                        if state == "error"
                        else "추가 답변 반영이 완료되었습니다."
                    ),
                    state=state,
                    expanded=state == "error",
                )
                st.rerun()


if __name__ == "__main__":
    main()
