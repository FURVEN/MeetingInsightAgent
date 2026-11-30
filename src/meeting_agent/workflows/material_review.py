"""Run the material reviewer, keep only findings its own tool results support."""

from __future__ import annotations

import json

from meeting_agent.agents.material_reviewer import (
    MATERIAL_REVIEW_MAX_TURNS,
    MaterialSession,
    Progress,
    ScreenReader,
    TurnProgress,
    create_material_reviewer_agent,
)
from meeting_agent.agents.runtime import AgentRunner
from meeting_agent.dev_checklist import CHECKLIST_BY_KEY, OPEN_STATUSES
from meeting_agent.errors import ConfigurationError
from meeting_agent.schemas import MaterialFinding, MaterialReview, PipelineResult, RpaBusinessAnalysisBatch
from meeting_agent.text_match import locate
from meeting_agent.tools.materials import Material


def material_review_input(batch: RpaBusinessAnalysisBatch, materials: list[Material]) -> str:
    tasks = []
    for segment, report in zip(batch.task_segments, batch.reports, strict=True):
        tasks.append({
            "task_id": segment.task_id,
            "task_name": segment.task_name,
            "purpose": report.purpose,
            "systems": report.systems,
            "input_data": report.input_data,
            "output_data": report.output_data,
            "open_items": [
                {"checklist_key": item.key, "label": CHECKLIST_BY_KEY[item.key].label, "status": item.status,
                 "known": item.detail, "missing": item.missing}
                for item in report.dev_checklist if item.status in OPEN_STATUSES
            ],
            "confirmed_items": [
                {"checklist_key": item.key, "label": CHECKLIST_BY_KEY[item.key].label, "detail": item.detail}
                for item in report.dev_checklist if item.status == "확인됨"
            ],
        })
    return (
        "다음 과제의 미확인 개발 착수 항목을 현업 자료로 확인하세요.\n\n"
        f"<tasks>\n{json.dumps(tasks, ensure_ascii=False, indent=2)}\n</tasks>\n\n"
        f"자료 파일: {', '.join(m.name for m in materials)}"
    )


def verify_findings(
    findings: list[MaterialFinding], session: MaterialSession, task_ids: set[str]
) -> tuple[list[MaterialFinding], int]:
    """Keep findings whose task, file and observed labels all check out; return the drop count.

    Each observed label must appear in what the agent's own tools returned for that file,
    so a column name or button the agent made up, or misremembered, does not pass.
    """

    kept = []
    for finding in findings:
        seen = "\n".join(session.observations.get(finding.source_file, []))
        grounded = (
            finding.task_id in task_ids
            and finding.source_file in session.materials
            and finding.detail.strip()
            and finding.observed
            and all(locate(label, seen) for label in finding.observed)
        )
        if grounded:
            kept.append(finding)
    return kept, len(findings) - len(kept)


def review_materials(
    result: PipelineResult,
    materials: list[Material],
    runner: AgentRunner,
    read_screen: ScreenReader,
    model: str,
    progress: Progress | None = None,
) -> tuple[list[MaterialFinding], list[str], int]:
    batch = result.report
    if result.imported_draft or not isinstance(batch, RpaBusinessAnalysisBatch):
        raise ConfigurationError("과제별 RPA 분석 결과에만 자료 보완을 쓸 수 있습니다.")
    session = MaterialSession({m.name: m for m in materials}, progress=progress)
    try:
        review = runner.run(
            create_material_reviewer_agent(model, session, read_screen),
            material_review_input(batch, materials),
            MaterialReview,
            max_turns=MATERIAL_REVIEW_MAX_TURNS,
            hooks=TurnProgress(session),
        )
    finally:
        session.flush()
    findings, rejected = verify_findings(review.findings, session, {s.task_id for s in batch.task_segments})
    return findings, review.notes, rejected


def findings_to_answers(findings: list[MaterialFinding]) -> dict[str, str]:
    """One answer per task and checklist item, each line naming the file it came from."""

    answers: dict[str, list[str]] = {}
    for finding in findings:
        line = f"[자료 {finding.source_file} · {finding.location}] {finding.detail}"
        if finding.missing:
            line += f" (추가 확인: {finding.missing})"
        answers.setdefault(f"{finding.task_id}.{finding.checklist_key}", []).append(line)
    return {key: "\n".join(lines) for key, lines in answers.items()}
