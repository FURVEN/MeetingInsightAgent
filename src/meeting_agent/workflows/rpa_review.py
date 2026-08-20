"""RPA completeness rules plus reviewer/enricher agent workflow steps."""

from __future__ import annotations

from typing import Literal

from meeting_agent.agents import create_rpa_enricher_agent, create_rpa_reviewer_agent
from meeting_agent.agents.runtime import AgentRunner
from meeting_agent.errors import ReportGenerationError
from meeting_agent.prompts import (
    rpa_enrichment_input,
    rpa_review_input,
)
from meeting_agent.renderer import render_report_markdown
from meeting_agent.schemas import (
    ClarificationQuestion,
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
    if not report.systems:
        gaps.append(
            _question(
                "systems",
                "업무에 사용하는 시스템·웹사이트·프로그램을 알려 주세요.",
                "접속 방식과 자동화 기술 선택에 필요한 정보입니다.",
                QuestionPriority.IMPORTANT,
                "SAP ERP, 사내 포털, Outlook, Excel",
            )
        )
    if not report.input_data or not report.output_data:
        gaps.append(
            _question(
                "input_output_data",
                "업무의 입력 자료와 최종 산출물은 무엇인가요? 파일 형식도 알려 주세요.",
                "데이터 형식과 결과 저장 방식을 알아야 인터페이스를 설계할 수 있습니다.",
                QuestionPriority.IMPORTANT,
                "입력: ERP 조회 결과 XLSX / 출력: 대사 결과 XLSX와 완료 메일",
            )
        )
    if not report.security_considerations:
        gaps.append(
            _question(
                "access_security",
                "개인정보·민감정보, 계정 권한, MFA/OTP 등 접속 제약이 있나요?",
                "보안과 인증 제약은 자동화 가능성과 운영 방식에 직접 영향을 줍니다.",
                QuestionPriority.IMPORTANT,
                "개인정보 포함, 전용 RPA 계정 필요, 로그인 시 OTP 사용",
            )
        )
    if all(
        _is_unknown(value)
        for value in (
            report.frequency,
            report.monthly_volume,
            report.average_handling_time,
        )
    ):
        gaps.append(
            _question(
                "workload",
                "업무 빈도, 월 처리량, 1회 또는 1건당 소요시간을 알려 주세요.",
                "자동화 우선순위와 기대효과를 계산하는 데 필요한 정보입니다.",
                QuestionPriority.IMPORTANT,
                "매일 1회, 월 2,000건, 건당 2분 또는 회당 90분",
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
    return gaps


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
    )[:MAX_QUESTIONS_PER_ROUND]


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


def _fallback_review(gaps: list[ClarificationQuestion]) -> RpaReviewDecision:
    score = _rule_score(gaps)
    return RpaReviewDecision(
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
        warnings = list(state.get("warnings", []))
        for segment, task_report in zip(
            report.task_segments, report.reports, strict=True
        ):
            task_result = review_rpa_completeness(
                {
                    "report": task_report,
                    "transcript": segment.source_text,
                    "warnings": [],
                    "clarification_round": state.get("clarification_round", 0),
                },
                runner,
                model,
            )
            task_review = task_result["rpa_review"]
            tagged_questions = [
                question.model_copy(
                    update={
                        "task_id": segment.task_id,
                        "field": f"{segment.task_id}.{question.field}",
                    }
                )
                for question in task_review.questions[:3]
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

        questions, deferred_count = _limit_batch_questions(task_reviews)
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
        if deferred_count:
            deferred_warning = (
                f"추가 확인 질문 {deferred_count}개는 한 번에 최대 "
                f"{MAX_QUESTIONS_PER_ROUND}개만 표시하는 정책에 따라 다음 검토 라운드로 미뤘습니다."
            )
            if deferred_warning not in warnings:
                warnings.append(deferred_warning)
        return {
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
            ),
            RpaReviewDecision,
        )
    except Exception:
        review = _fallback_review(deterministic)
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
            "action": action,
            "completeness_score": min(review.completeness_score, rule_score),
            "questions": questions,
        }
    )
    return {
        "rpa_review": normalized_review,
        "warnings": warnings,
        "current_step": "rpa_reviewed",
    }


def enrich_rpa_report(state: WorkflowState, runner: AgentRunner, model: str) -> dict:
    report = state["report"]
    if isinstance(report, RpaBusinessAnalysisBatch):
        all_answers = state.get("clarification_answers", {})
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
                "report": task_report,
                "transcript": segment.source_text,
                "clarification_answers": task_answers,
            }
            if task_review:
                task_state["rpa_review"] = task_review
            task_result = enrich_rpa_report(task_state, runner, model)
            updated_reports.append(task_result.get("report", task_report))
        updated_batch = report.model_copy(update={"reports": updated_reports})
        return {"report": updated_batch, "current_step": "rpa_answers_applied"}
    if not isinstance(report, RpaBusinessAnalysisReport):
        raise TypeError("추가 답변을 반영할 RPA 업무분석서가 필요합니다.")

    answers = {
        field.strip(): answer.strip()
        for field, answer in state.get("clarification_answers", {}).items()
        if field.strip() and answer.strip()
    }
    if not answers:
        return {"current_step": "rpa_answers_applied"}

    try:
        updated = runner.run(
            create_rpa_enricher_agent(model),
            rpa_enrichment_input(
                state["transcript"],
                report,
                state.get("rpa_review"),
                answers,
            ),
            RpaBusinessAnalysisReport,
        )
    except Exception as exc:
        raise ReportGenerationError(
            "추가 답변을 RPA 업무분석서에 반영하지 못했습니다. 다시 시도해 주세요."
        ) from exc
    return {"report": updated, "current_step": "rpa_answers_applied"}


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
    has_blocking = any(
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
