"""RPA completeness rules plus reviewer/enricher agent workflow steps."""

from __future__ import annotations

from typing import Literal

from meeting_agent.agents import create_rpa_enricher_agent, create_rpa_reviewer_agent
from meeting_agent.agents.runtime import AgentRunner
from meeting_agent.dev_checklist import CHECKLIST_BY_KEY, OPEN_STATUSES
from meeting_agent.errors import ReportGenerationError
from meeting_agent.prompts import (
    rpa_enrichment_input,
    rpa_review_input,
)
from meeting_agent.renderer import render_report_markdown
from meeting_agent.workflows.report_validation import normalize_dev_checklist
from meeting_agent.schemas import (
    CitedReport,
    ClarificationQuestion,
    MaterialRequest,
    WorkflowState,
    PipelineStatus,
    QuestionPriority,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
    RpaReviewAction,
    RpaReviewDecision,
)


MAX_QUESTIONS_PER_ROUND = 5
UNKNOWN_VALUES = {"", "미정", "모름", "확인 필요", "알 수 없음", "해당 사항 없음"}
PRIORITY_ORDER = {
    QuestionPriority.BLOCKING: 0,
    QuestionPriority.IMPORTANT: 1,
    QuestionPriority.OPTIONAL: 2,
}


def _is_unknown(value: str | None) -> bool:
    return value is None or value.strip().lower() in UNKNOWN_VALUES


def _question(
    field: str,
    question: str,
    reason: str,
    priority: QuestionPriority,
    example_answer: str,
) -> ClarificationQuestion:
    return ClarificationQuestion(
        field=field,
        question=question,
        reason=reason,
        priority=priority,
        example_answer=example_answer,
    )


def detect_rpa_gaps(report: RpaBusinessAnalysisReport) -> list[ClarificationQuestion]:
    """Return deterministic, high-impact gaps before trusting an LLM review."""

    gaps: list[ClarificationQuestion] = []
    if not report.process_steps:
        gaps.append(
            _question(
                "process_steps",
                "실제 업무를 시작부터 완료까지 순서대로 설명해 주세요.",
                "업무 단계가 없으면 자동화 대상 동작을 설계할 수 없습니다.",
                QuestionPriority.BLOCKING,
                "1) ERP 로그인 2) 전일 자료 조회 3) 엑셀 다운로드 4) 결과 메일 발송",
            )
        )
    if not report.automation_scope:
        gaps.append(
            _question(
                "automation_scope",
                "사람 업무 중 어디부터 어디까지 자동화하려는지 알려 주세요.",
                "자동화 경계가 없으면 구축 범위와 완료 기준을 정할 수 없습니다.",
                QuestionPriority.BLOCKING,
                "자료 다운로드부터 정상 건 대사 및 결과 파일 저장까지",
            )
        )
    if not report.exceptions and not report.out_of_scope:
        gaps.append(
            _question(
                "human_judgment",
                "사람의 판단·승인이나 자동 처리하면 안 되는 예외가 있나요?",
                "사람이 개입해야 할 단계를 누락하면 잘못된 자동 처리가 발생할 수 있습니다.",
                QuestionPriority.BLOCKING,
                "금액 불일치 건은 담당자가 확인하고 팀장 승인 후 처리",
            )
        )
    if _is_unknown(report.process_owner):
        gaps.append(
            _question(
                "process_owner",
                "업무 기준과 예외를 최종 확인할 담당 역할은 누구인가요?",
                "업무 규칙 검증과 운영 중 예외 대응 책임자를 정해야 합니다.",
                QuestionPriority.IMPORTANT,
                "재무운영팀 대사 담당자(개인명 대신 역할명 가능)",
            )
        )
    gaps.extend(_checklist_questions(report))
    gaps.extend(_interpretation_questions(report))
    return gaps


def _interpretation_questions(report: RpaBusinessAnalysisReport) -> list[ClarificationQuestion]:
    """Ask the business to confirm each interpretation the analyst could not be sure of."""

    return [
        _question(
            f"interpretation_{index}",
            f"‘{item.original}’은(는) ‘{item.interpreted}’라는 뜻이 맞나요?",
            f"원문을 문맥으로 해석했습니다. 근거: {item.basis}" if item.basis else "원문을 문맥으로 해석했습니다.",
            QuestionPriority.IMPORTANT,
            "맞습니다 / 아닙니다, ○○를 말한 것입니다",
        )
        for index, item in enumerate(report.interpretations, 1)
        if item.confidence == "낮음"
    ]


def _checklist_questions(report: RpaBusinessAnalysisReport) -> list[ClarificationQuestion]:
    """One question per development-checklist item that is not confirmed yet."""

    questions = []
    for item in normalize_dev_checklist(report.dev_checklist):
        if item.status not in OPEN_STATUSES:
            continue
        spec = CHECKLIST_BY_KEY[item.key]
        reason = spec.reason
        if item.status == "일부 확인" and item.detail:
            reason = f"확인된 내용: {item.detail} · {spec.reason}"
        questions.append(
            _question(
                item.key,
                item.missing or spec.question,
                reason,
                QuestionPriority(spec.priority),
                spec.example,
            )
        )
    return questions


def checklist_material_requests(report: RpaBusinessAnalysisReport) -> list[MaterialRequest]:
    return [
        MaterialRequest(description=spec.material[0], reason=spec.material[1])
        for item in normalize_dev_checklist(report.dev_checklist)
        if item.status in OPEN_STATUSES
        and (spec := CHECKLIST_BY_KEY[item.key]).material
    ]


def _merge_materials(*groups: list[MaterialRequest]) -> list[MaterialRequest]:
    merged: dict[str, MaterialRequest] = {}
    for request in (r for group in groups for r in group):
        merged.setdefault(" ".join(request.description.split()), request)
    return list(merged.values())


def _merge_questions(
    deterministic: list[ClarificationQuestion],
    reviewed: list[ClarificationQuestion],
) -> list[ClarificationQuestion]:
    merged: dict[str, ClarificationQuestion] = {}
    for item in [*deterministic, *reviewed]:
        key = item.field.strip().lower()
        if key not in merged:
            merged[key] = item
    return sorted(
        merged.values(),
        key=lambda item: (PRIORITY_ORDER[item.priority], item.field),
    )


def _rule_score(questions: list[ClarificationQuestion]) -> int:
    blocking = sum(item.priority == QuestionPriority.BLOCKING for item in questions)
    important = sum(item.priority == QuestionPriority.IMPORTANT for item in questions)
    return max(0, 100 - blocking * 20 - important * 8)


def _limit_batch_questions(
    task_reviews: list[RpaReviewDecision],
) -> tuple[list[ClarificationQuestion], int]:
    """Select at most five questions while giving each task a fair first chance."""

    groups = [
        sorted(
            review.questions,
            key=lambda item: (PRIORITY_ORDER[item.priority], item.field),
        )
        for review in task_reviews
        if review.questions
    ]
    total = sum(len(group) for group in groups)
    selected: list[ClarificationQuestion] = []

    first_per_task = sorted(
        (group[0] for group in groups),
        key=lambda item: (
            PRIORITY_ORDER[item.priority],
            item.task_id or "",
            item.field,
        ),
    )
    selected.extend(first_per_task[:MAX_QUESTIONS_PER_ROUND])

    if len(selected) < MAX_QUESTIONS_PER_ROUND:
        selected_fields = {(item.task_id, item.field) for item in selected}
        remaining = sorted(
            (
                item
                for group in groups
                for item in group
                if (item.task_id, item.field) not in selected_fields
            ),
            key=lambda item: (
                PRIORITY_ORDER[item.priority],
                item.task_id or "",
                item.field,
            ),
        )
        selected.extend(remaining[: MAX_QUESTIONS_PER_ROUND - len(selected)])

    return selected, total - len(selected)


def _fallback_review(
    gaps: list[ClarificationQuestion], materials: list[MaterialRequest] | None = None
) -> RpaReviewDecision:
    score = _rule_score(gaps)
    return RpaReviewDecision(
        material_requests=materials or [],
        action=RpaReviewAction.ASK_USER if gaps else RpaReviewAction.APPROVE,
        completeness_score=score,
        questions=gaps[:MAX_QUESTIONS_PER_ROUND],
        contradictions=[],
        summary=(
            "자동화 설계에 필요한 핵심 정보를 추가로 확인해야 합니다."
            if gaps
            else "RPA 검토에 필요한 핵심 정보가 갖춰져 있습니다."
        ),
    )


def review_rpa_completeness(
    state: WorkflowState, runner: AgentRunner, model: str
) -> dict:
    report = state["report"]
    if isinstance(report, RpaBusinessAnalysisBatch):
        task_reviews: list[RpaReviewDecision] = []
        cached = state.get("task_reviews", {})
        reviewed = {}
        warnings = [w for w in state.get("warnings", []) if not w.startswith("추가 확인 질문 ")]
        for segment, task_report in zip(
            report.task_segments, report.reports, strict=True
        ):
            prefix = segment.task_id + "."
            if segment.task_id in cached and segment.task_id not in state.get("changed_tasks", []):
                task_review = cached[segment.task_id]
                task_result = {}
            elif state.get("resume_rpa_review") and segment.task_id not in state.get("changed_tasks", []):
                task_review = _fallback_review(detect_rpa_gaps(task_report), checklist_material_requests(task_report))
                task_result = {}
            else:
                task_result = review_rpa_completeness(
                    {
                        "report": task_report, "transcript": segment.source_text,
                        "citations": [e.citation for e in state.get("evidence", []) if e.citation and e.citation.task_id == segment.task_id],
                        "answer_sources": {k: v for k, v in state.get("answer_sources", {}).items() if k.startswith(prefix)},
                        "clarification_round": state.get("clarification_round", 0),
                        "glossary": state.get("glossary", {}),
                    }, runner, model,
                )
                task_review = task_result["rpa_review"]
            task_review = task_review.model_copy(update={"questions": _merge_questions(detect_rpa_gaps(task_report), task_review.questions)})
            previous = cached.get(segment.task_id)
            if previous:
                held = [q for q in previous.questions if prefix + q.field in state.get("deferred_fields", [])]
                task_review = task_review.model_copy(update={"questions": _merge_questions(held, task_review.questions)})
            reviewed[segment.task_id] = task_review
            tagged_questions = [
                question.model_copy(
                    update={
                        "task_id": segment.task_id,
                        "field": f"{segment.task_id}.{question.field}",
                    }
                )
                for question in task_review.questions
                if prefix + question.field not in state.get("deferred_fields", [])
                # Only an analyst's own answer settles a question. Material answers usually fill
                # part of an item, and the checklist re-asks what is still missing.
                and not any(k.startswith(prefix + question.field + ".round") for k in state.get("answer_sources", {}))
            ]
            tagged_review = task_review.model_copy(
                update={
                    "questions": tagged_questions,
                    "contradictions": [
                        f"[{segment.task_id} {segment.task_name}] {item}"
                        for item in task_review.contradictions
                    ],
                }
            )
            task_reviews.append(tagged_review)
            for warning in task_result.get("warnings", []):
                if warning not in warnings:
                    warnings.append(warning)

        shortlist = [r.model_copy(update={"questions": r.questions[:3]}) for r in task_reviews]
        questions, deferred_count = _limit_batch_questions(shortlist)
        deferred_count += sum(max(0, len(r.questions) - 3) for r in task_reviews)
        contradictions = [
            item for review in task_reviews for item in review.contradictions
        ]
        if questions:
            action = RpaReviewAction.ASK_USER
        elif any(review.action == RpaReviewAction.REVISE for review in task_reviews):
            action = RpaReviewAction.REVISE
        else:
            action = RpaReviewAction.APPROVE
        score = round(
            sum(review.completeness_score for review in task_reviews)
            / len(task_reviews)
        )
        review = RpaReviewDecision(
            action=action,
            completeness_score=score,
            questions=questions,
            contradictions=contradictions,
            summary=(
                f"{len(report.reports)}개 과제를 검토했으며 "
                f"전체 {len(questions) + deferred_count}개 중 {len(questions)}개 "
                "추가 확인 질문을 표시합니다."
                if questions
                else f"{len(report.reports)}개 과제의 핵심 정보 검토를 완료했습니다."
            ),
        )
        deferred = set(state.get("deferred_fields", []))
        blocked = any(f"{tid}.{q.field}" in deferred and q.priority == QuestionPriority.BLOCKING
                      for tid, item in reviewed.items() for q in item.questions)
        if blocked and "보류한 필수 질문은 현업 확인이 필요합니다." not in warnings:
            warnings.append("보류한 필수 질문은 현업 확인이 필요합니다.")
        if deferred_count:
            deferred_warning = (
                f"추가 확인 질문 {deferred_count}개는 답변 폼에 표시하지 않았습니다. "
                f"답변 폼은 한 번에 {MAX_QUESTIONS_PER_ROUND}개만 보여주며, 전체 질문은 "
                "'현업 확인 정리' 탭에서 내려받을 수 있습니다."
            )
            if deferred_warning not in warnings:
                warnings.append(deferred_warning)
        return {
            "task_reviews": reviewed,
            "notion_publish_blocked": blocked,
            "rpa_review": review,
            "warnings": warnings,
            "current_step": "rpa_reviewed",
        }
    if not isinstance(report, RpaBusinessAnalysisReport):
        raise TypeError("RPA Reviewer Agent에는 RPA 업무분석서가 필요합니다.")

    deterministic = detect_rpa_gaps(report)
    warnings = list(state.get("warnings", []))
    try:
        review = runner.run(
            create_rpa_reviewer_agent(model),
            rpa_review_input(
                state["transcript"],
                report,
                state.get("clarification_round", 0),
                state.get("glossary"),
                deterministic,
            ) + "\n이 과제의 기존 근거: " + str([c.model_dump() for c in state.get("citations", [])])
            + "\n기존 보충 답변: " + str(state.get("answer_sources", {}))
            + "\n이미 확인된 사실을 묻지 마세요. 질문 reason에는 답에 따라 달라질 설계 결정을 적으세요. "
              "자료 요청은 material_requests에 목적과 함께 제안하세요. 모순은 conflicts에 질문과 양쪽 원문 인용을 적으세요.",
            RpaReviewDecision,
        )
    except Exception:
        review = _fallback_review(deterministic, checklist_material_requests(report))
        warnings.append(
            "RPA Reviewer Agent의 의미 검토를 완료하지 못해 필수 항목 규칙으로 대신 점검했습니다."
        )

    questions = _merge_questions(deterministic, review.questions)
    rule_score = _rule_score(questions)

    if questions:
        action = RpaReviewAction.ASK_USER
    elif review.action == RpaReviewAction.REVISE and review.contradictions:
        action = RpaReviewAction.REVISE
    else:
        action = RpaReviewAction.APPROVE

    normalized_review = review.model_copy(
        update={
            "material_requests": _merge_materials(checklist_material_requests(report), review.material_requests),
            "action": action,
            "completeness_score": min(review.completeness_score, rule_score),
            "questions": questions[:MAX_QUESTIONS_PER_ROUND],
        }
    )
    return {
        "rpa_review": normalized_review,
        "warnings": warnings,
        "current_step": "rpa_reviewed",
    }


def enrich_rpa_report(
    state: WorkflowState, runner: AgentRunner, model: str, *, task_id: str = ""
) -> dict:
    report = state["report"]
    if isinstance(report, RpaBusinessAnalysisBatch):
        all_answers = state.get("clarification_answers", {})
        citations = []
        updated_reports: list[RpaBusinessAnalysisReport] = []
        aggregate_review = state.get("rpa_review")
        for segment, task_report in zip(
            report.task_segments, report.reports, strict=True
        ):
            prefix = f"{segment.task_id}."
            task_answers = {
                field.removeprefix(prefix): answer
                for field, answer in all_answers.items()
                if field.startswith(prefix)
            }
            task_questions = (
                [
                    question.model_copy(
                        update={"field": question.field.removeprefix(prefix)}
                    )
                    for question in aggregate_review.questions
                    if question.task_id == segment.task_id
                ]
                if aggregate_review
                else []
            )
            task_review = (
                aggregate_review.model_copy(update={"questions": task_questions})
                if aggregate_review
                else None
            )
            task_state: WorkflowState = {
                "glossary": state.get("glossary", {}),
                "report": task_report,
                "transcript": segment.source_text,
                "clarification_answers": task_answers,
                "answer_sources": {k: v for k, v in state.get("answer_sources", {}).items() if k.startswith(prefix)},
            }
            if task_review:
                task_state["rpa_review"] = task_review
            if segment.task_id in state.get("changed_tasks", []) and not task_answers:
                task_state["changed_tasks"] = [segment.task_id]
            task_result = enrich_rpa_report(task_state, runner, model, task_id=segment.task_id)
            citations.extend(task_result.get("citations", [
                c for c in state.get("citations", []) if c.task_id == segment.task_id
            ]))
            updated_reports.append(task_result.get("report", task_report))
        updated_batch = report.model_copy(update={"reports": updated_reports})
        return {"report": updated_batch, "citations": citations, "current_step": "rpa_answers_applied"}
    if not isinstance(report, RpaBusinessAnalysisReport):
        raise TypeError("추가 답변을 반영할 RPA 업무분석서가 필요합니다.")

    answers = {
        field.strip(): answer.strip()
        for field, answer in state.get("clarification_answers", {}).items()
        if field.strip() and answer.strip()
    }
    if not answers and not state.get("changed_tasks"):
        return {"current_step": "rpa_answers_applied"}

    try:
        updated = runner.run(
            create_rpa_enricher_agent(model),
            rpa_enrichment_input(
                state["transcript"],
                report,
                state.get("rpa_review"),
                state.get("answer_sources") or answers,
                state.get("glossary"),
            ) + f"\n과제 ID: {task_id}\n현재 배정된 원문 구간과 답변으로 보고서 전체를 갱신하세요.",
            CitedReport[RpaBusinessAnalysisReport],
        )
    except Exception as exc:
        raise ReportGenerationError(
            "추가 답변을 RPA 업무분석서에 반영하지 못했습니다. 다시 시도해 주세요."
        ) from exc
    return {
        "report": updated.report,
        "citations": [c for c in updated.citations if c.task_id == task_id],
        "current_step": "rpa_answers_applied",
    }


def prepare_rpa_revision(state: WorkflowState) -> dict:
    review = state["rpa_review"]
    errors = [*review.contradictions]
    if not errors:
        errors = [review.summary]
    return {"validation_errors": errors, "current_step": "rpa_revision_requested"}


def pause_for_clarification(state: WorkflowState) -> dict:
    return {
        "report_markdown": render_report_markdown(state["report"]),
        "status": PipelineStatus.NEEDS_INPUT,
        "notion_publish_blocked": True,
        "current_step": "awaiting_user_input",
    }


def accept_rpa_review_warnings(
    state: WorkflowState,
    *,
    reason: Literal["clarification_limit", "revision_limit"],
) -> dict:
    review = state["rpa_review"]
    has_blocking = state.get("notion_publish_blocked", False) or any(
        item.priority == QuestionPriority.BLOCKING for item in review.questions
    ) or bool(review.contradictions)
    reason_message = (
        "추가 확인 라운드 한도에 도달하여 미확인 항목을 경고로 남기고 분석을 계속합니다."
        if reason == "clarification_limit"
        else "보고서 자동 수정 재시도 한도에 도달하여 남은 모순을 경고로 남기고 분석을 계속합니다."
    )
    warnings = [*state.get("warnings", []), reason_message]
    if has_blocking:
        warnings.append("필수 확인사항이 남아 있어 Notion 자동 게시를 차단했습니다.")
    return {
        "warnings": warnings,
        "notion_publish_blocked": has_blocking,
        "current_step": "rpa_review_accepted_with_warning",
    }
