from __future__ import annotations

from meeting_agent.schemas import Citation
from meeting_agent.workflows.evidence import target_fields
from meeting_agent.workflows.report_validation import validate_report
from meeting_agent.schemas import (
    ActionItem,
    WorkflowState,
    MeetingClassification,
    MeetingReport,
    MeetingType,
    RpaBusinessAnalysisReport,
)


def cited_state(report):
    citations = [
        Citation(task_id="", field=field, claim=claim, source="transcript", quote=claim)
        for field, _, claim in target_fields(report)
    ]
    return {"report": report, "citations": citations, "transcript": " ".join(c.quote for c in citations)}


def test_valid_report_has_no_errors(
    report: MeetingReport, classification: MeetingClassification
) -> None:
    result = validate_report({**cited_state(report), "classification": classification})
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
    result = validate_report(cited_state(rpa_report))
    assert result["validation_errors"] == []
    assert result["report"].process_name == "거래내역 대사"


def test_dev_checklist_is_normalized_to_every_item_in_order() -> None:
    from meeting_agent.dev_checklist import DEV_CHECKLIST_KEYS
    from meeting_agent.schemas import DevChecklistItem
    from meeting_agent.workflows.report_validation import normalize_dev_checklist

    items = normalize_dev_checklist([
        DevChecklistItem(key="output_spec", status="확인됨", detail="XLSX", missing=""),
        DevChecklistItem(key="output_spec", status="미확인", detail="", missing="중복"),
        DevChecklistItem(key="system_access", status="확인됨", detail=" ", missing=""),
    ])

    assert [item.key for item in items] == list(DEV_CHECKLIST_KEYS)
    by_key = {item.key: item for item in items}
    assert by_key["output_spec"].detail == "XLSX"  # first occurrence wins
    assert by_key["system_access"].status == "미확인"  # confirmed without detail is not confirmed
    assert by_key["notification"].status == "미확인"  # missing keys are filled in


def test_action_item_status_is_one_of_four_values() -> None:
    # Free-form statuses from models and earlier work files map onto the four the report uses.
    statuses = {"진행 예정": "예정", "완료 예정": "예정", "담당자 미정": "예정", "미정": "예정", "": "예정",
                "진행 중": "진행 중", "진행중": "진행 중", "완료": "완료", "보류": "보류"}
    for raw, expected in statuses.items():
        assert ActionItem(task="정리", status=raw).status == expected
    assert ActionItem.model_json_schema()["properties"]["status"]["enum"] == ["예정", "진행 중", "완료", "보류"]
