from __future__ import annotations

import pytest
from pydantic import ValidationError

from meeting_agent.schemas import (
    ActionItem,
    MeetingClassification,
    MeetingType,
    ReportTemplate,
    RpaBusinessAnalysisReport,
)


def test_all_meeting_types_are_valid() -> None:
    for meeting_type in MeetingType:
        value = MeetingClassification(
            meeting_type=meeting_type,
            confidence=0.5,
            reason="테스트 근거",
        )
        assert value.meeting_type == meeting_type


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_classification_confidence_must_be_in_range(confidence: float) -> None:
    with pytest.raises(ValidationError):
        MeetingClassification(
            meeting_type=MeetingType.OTHER,
            confidence=confidence,
            reason="테스트",
        )


def test_action_item_rejects_blank_task() -> None:
    with pytest.raises(ValidationError):
        ActionItem(task="   ")


def test_action_item_normalizes_unknown_fields() -> None:
    item = ActionItem(task="확인", owner="", due_date="  ")
    assert item.owner == "미정"
    assert item.due_date == "미정"


def test_rpa_template_value_is_available() -> None:
    assert ReportTemplate.RPA_BUSINESS_ANALYSIS.value == "rpa_business_analysis"


def test_rpa_report_normalizes_unknown_basic_fields() -> None:
    report = RpaBusinessAnalysisReport(
        title="RPA 분석",
        department="",
        process_name="자료 취합",
        process_owner=" ",
        purpose="자료를 취합합니다.",
        current_process_summary="담당자가 파일을 취합합니다.",
    )
    assert report.department == "미정"
    assert report.process_owner == "미정"
