from __future__ import annotations

from meeting_agent.workflows.report_validation import validate_report
from meeting_agent.schemas import (
    ActionItem,
    WorkflowState,
    MeetingClassification,
    MeetingReport,
    MeetingType,
    RpaBusinessAnalysisReport,
)


def test_valid_report_has_no_errors(
    report: MeetingReport, classification: MeetingClassification
) -> None:
    result = validate_report({"report": report, "classification": classification})
    assert result["validation_errors"] == []


def test_report_type_must_match_classification(
    report: MeetingReport, classification: MeetingClassification
) -> None:
    changed = report.model_copy(update={"meeting_type": MeetingType.OTHER})
    result = validate_report({"report": changed, "classification": classification})
    assert "분류 결과와 회의록의 회의 유형이 다릅니다." in result["validation_errors"]


def test_blank_fields_are_reported(classification: MeetingClassification) -> None:
    invalid = MeetingReport.model_construct(
        title=" ",
        meeting_type=classification.meeting_type,
        one_line_summary=" ",
        overview=" ",
        agendas=[""],
        decisions=[],
        action_items=[
            ActionItem.model_construct(task="", owner="", due_date="", status="")
        ],
        risks=[],
        open_questions=[],
        keywords=[],
    )
    state: WorkflowState = {"report": invalid, "classification": classification}
    result = validate_report(state)
    assert len(result["validation_errors"]) >= 5
    normalized = result["report"].action_items[0]
    assert normalized.owner == "미정"
    assert normalized.due_date == "미정"


def test_rpa_report_is_validated_independently(
    rpa_report: RpaBusinessAnalysisReport,
) -> None:
    result = validate_report({"report": rpa_report})
    assert result["validation_errors"] == []
    assert result["report"].process_name == "거래내역 대사"
