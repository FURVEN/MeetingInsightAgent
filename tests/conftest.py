from __future__ import annotations

import re

from meeting_agent.schemas import CitedReport, Citation
from meeting_agent.workflows.evidence import target_fields

from types import SimpleNamespace

import pytest

from meeting_agent.dev_checklist import DEV_CHECKLIST
from meeting_agent.schemas import (
    ActionItem,
    DevChecklistItem,
    MeetingClassification,
    MeetingReport,
    MeetingType,
    RpaBusinessAnalysisReport,
    RpaProcessStep,
    RpaReviewAction,
    RpaReviewDecision,
    RpaTaskBatch,
    RpaTaskSegment,
)


class FakeResponses:
    def __init__(self, values: list[object]):
        self.values = list(values)
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if not self.values:
            raise AssertionError("예상하지 않은 Responses API 호출입니다.")
        value = self.values.pop(0)
        if isinstance(value, Exception):
            raise value
        return SimpleNamespace(output_parsed=value)


class FakeTranscriptions:
    def __init__(self, transcript: str):
        self.transcript = transcript
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=self.transcript)


class FakeOpenAI:
    def __init__(self, transcript: str, responses: list[object]):
        self.responses = FakeResponses(responses)
        self.audio = SimpleNamespace(transcriptions=FakeTranscriptions(transcript))

    def run(self, agent, prompt: str, output_type, *, max_turns: int = 1, hooks=None):
        """Implement the same narrow contract as the production AgentRunner."""

        response = self.responses.parse(
            agent_name=agent.name,
            max_turns=max_turns,
            tool_names=[tool.name for tool in getattr(agent, "tools", [])],
            model=agent.model,
            reasoning_effort=getattr(agent.model_settings.reasoning, "effort", None),
            prompt=prompt,
            output_type=output_type,
        )
        value = response.output_parsed
        if callable(value) and not isinstance(value, type):
            value = value(agent)  # a scripted agent turn, e.g. one that calls the agent's tools
        if issubclass(output_type, CitedReport) and isinstance(value, (MeetingReport, RpaBusinessAnalysisReport)):
            source = re.search(r"<(?:task_)?transcript>\s*(.*?)\s*</(?:task_)?transcript>", prompt, re.S)[1]
            task = re.search(r"과제 ID: (T\d+)", prompt)
            citations = [
                Citation(task_id=task[1] if task else "", field=field, claim=claim,
                         source="transcript", quote=source.split(".")[0])
                for field, _, claim in target_fields(value)
            ]
            return output_type(report=value, citations=citations)
        if isinstance(value, output_type):
            return value
        return output_type.model_validate(value)


@pytest.fixture
def classification() -> MeetingClassification:
    return MeetingClassification(
        meeting_type=MeetingType.PROJECT,
        confidence=0.9,
        reason="프로젝트 일정과 역할을 논의했습니다.",
    )


@pytest.fixture
def report() -> MeetingReport:
    return MeetingReport(
        title="신규 서비스 개발 회의",
        meeting_type=MeetingType.PROJECT,
        one_line_summary="출시 일정과 담당 업무를 확정했습니다.",
        overview="신규 서비스 PoC의 일정과 담당자를 논의했습니다.",
        agendas=["PoC 범위", "출시 일정"],
        decisions=["금요일까지 PoC를 완성한다."],
        action_items=[
            ActionItem(task="화면 초안 작성", owner="민수", due_date="금요일")
        ],
        risks=["API 사용량 확인 필요"],
        open_questions=["운영 배포 일정"],
        keywords=["PoC", "일정"],
    )


@pytest.fixture
def rpa_report() -> RpaBusinessAnalysisReport:
    return RpaBusinessAnalysisReport(
        title="거래내역 대사 업무 RPA 분석",
        department="재무팀",
        process_name="거래내역 대사",
        process_owner="김담당",
        purpose="내부 거래내역과 은행 거래내역의 일치 여부를 확인합니다.",
        trigger="매 영업일 오전",
        frequency="일 1회",
        monthly_volume="약 1,000건",
        average_handling_time="약 90분",
        systems=["ERP", "인터넷뱅킹"],
        input_data=["ERP 거래내역", "은행 거래내역"],
        output_data=["대사 결과 파일"],
        current_process_summary="두 시스템에서 파일을 내려받아 항목별 금액을 비교합니다.",
        process_steps=[
            RpaProcessStep(
                order=1,
                actor="재무 담당자",
                action="ERP에서 거래내역을 다운로드합니다.",
                system="ERP",
                input_data="조회 기간",
                output_data="거래내역 파일",
            )
        ],
        business_rules=["거래일자와 금액이 모두 일치해야 정상으로 처리합니다."],
        exceptions=["부분 입금은 담당자가 직접 확인합니다."],
        pain_points=["반복적인 파일 다운로드와 비교에 시간이 오래 걸립니다."],
        automation_scope=["파일 다운로드", "정상 건 자동 대사"],
        out_of_scope=["부분 입금 판단"],
        automation_feasibility="높음",
        expected_benefits=["반복 작업 시간 절감"],
        risks=["시스템 화면 변경 시 재점검 필요"],
        security_considerations=["금융정보 접근 권한 확인"],
        dependencies=["RPA 계정 발급"],
        open_questions=["부분 입금 판단 기준 확인"],
        action_items=[
            ActionItem(task="예외 유형 정리", owner="김담당", due_date="금요일")
        ],
        dev_checklist=confirmed_checklist(),
    )


def confirmed_checklist() -> list[DevChecklistItem]:
    """A development checklist with every item confirmed, so approval flows stay approvable."""

    return [
        DevChecklistItem(key=spec.key, status="확인됨", detail=f"{spec.label} 확인 내용", missing="")
        for spec in DEV_CHECKLIST
    ]


@pytest.fixture
def approved_rpa_review() -> RpaReviewDecision:
    return RpaReviewDecision(
        action=RpaReviewAction.APPROVE,
        completeness_score=95,
        questions=[],
        contradictions=[],
        summary="자동화 검토에 필요한 핵심 정보가 갖춰져 있습니다.",
    )


@pytest.fixture
def rpa_task_batch() -> RpaTaskBatch:
    return RpaTaskBatch(
        title="재무팀 RPA 과제 일괄 분석",
        shared_context=["재무팀 담당자가 수행합니다."],
        tasks=[
            RpaTaskSegment(
                task_id="T01",
                order=1,
                task_name="거래내역 대사",
                source_text=(
                    "담당자가 ERP와 은행에서 거래내역을 내려받아 비교합니다. "
                    "정상 건은 자동화하고 부분 입금은 사람이 확인합니다."
                ),
                segmentation_reason="하나의 독립된 대사 업무를 설명합니다.",
            )
        ],
    )
