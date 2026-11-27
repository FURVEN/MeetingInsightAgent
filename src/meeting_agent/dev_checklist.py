"""Single definition of what an RPA developer must know before building a bot.

Prompts, validation, gap questions and rendering all read this table, so adding or
renaming an item happens here only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


ChecklistStatus = Literal["확인됨", "일부 확인", "미확인", "해당 없음"]
OPEN_STATUSES = ("미확인", "일부 확인")
DONE_STATUSES = ("확인됨", "해당 없음")


@dataclass(frozen=True)
class ChecklistSpec:
    key: str
    label: str
    scope: str
    question: str
    reason: str
    example: str
    priority: Literal["blocking", "important"]
    material: tuple[str, str] | None = None


DEV_CHECKLIST: tuple[ChecklistSpec, ...] = (
    ChecklistSpec(
        "trigger_schedule", "실행 조건·일정",
        "시작 트리거, 실행 시각·주기, 마감·SLA, 휴일·월말 처리",
        "봇은 언제 무엇을 계기로 시작하고 언제까지 끝나야 하나요? 휴일·월말 처리도 알려 주세요.",
        "스케줄·트리거 설정과 처리 마감 기준을 정해야 합니다.",
        "영업일 오전 8시 자동 시작, 9시 30분까지 완료, 휴일 다음 영업일에 합산 처리",
        "blocking",
    ),
    ChecklistSpec(
        "system_access", "시스템 접속·인증",
        "시스템 유형(웹·SAP GUI·설치형), 접속 경로, 로그인 계정, MFA/OTP, 봇 전용 계정 가능 여부",
        "각 시스템의 접속 방식(웹 주소·SAP·설치형)과 로그인 방식(계정, MFA/OTP), 봇 전용 계정 발급 가능 여부를 알려 주세요.",
        "접속 방식과 인증 제약이 자동화 기술과 무인 실행 가능 여부를 결정합니다.",
        "ERP는 웹(내부망 URL), 개인 계정+OTP, RPA 전용 계정 발급 가능",
        "blocking",
    ),
    ChecklistSpec(
        "screen_navigation", "화면·메뉴 경로",
        "단계별 화면·메뉴 경로, 조작 대상(버튼·필드·조회 조건)",
        "각 단계에서 들어가는 메뉴 경로와 입력하는 조회 조건·누르는 버튼을 알려 주세요.",
        "개발자가 화면 요소를 지정하려면 메뉴 경로와 조작 대상이 필요합니다.",
        "회계 > 거래조회 > 일별 거래내역, 조회기간=전일, [엑셀 다운로드] 버튼",
        "important",
        ("업무 수행 화면 녹화 또는 단계별 화면 캡처", "메뉴 경로와 조작 대상을 개발자가 그대로 확인하기 위해"),
    ),
    ChecklistSpec(
        "input_spec", "입력 자료 명세",
        "입력 자료의 위치·경로, 파일 형식, 파일명 규칙, 시트·필수 열",
        "입력 자료는 어디에서(경로·메일·시스템) 어떤 형식과 파일명으로 받나요? 꼭 필요한 열도 알려 주세요.",
        "입력 위치와 형식이 정해져야 읽기 로직과 검증을 만들 수 있습니다.",
        "공유 폴더 \\\\fs\\재무\\거래내역, XLSX, 파일명 거래내역_YYYYMMDD, 필수 열: 거래일자·금액·계좌",
        "blocking",
        ("비식별 처리한 입력 자료 샘플", "실제 열 구성과 형식을 확인하기 위해"),
    ),
    ChecklistSpec(
        "output_spec", "산출물 명세",
        "결과물 형식, 저장 위치, 파일명 규칙, 전달 대상·방법",
        "결과물은 어떤 형식과 파일명으로 어디에 저장하고, 누구에게 어떻게 전달하나요?",
        "산출물 형식과 전달 방식이 봇의 완료 조건입니다.",
        "XLSX, 공유 폴더 결과 폴더, 대사결과_YYYYMMDD, 팀 메일로 완료 공유",
        "blocking",
        ("산출물 양식 또는 기존 결과물 샘플", "열 구성과 표시 방식을 그대로 맞추기 위해"),
    ),
    ChecklistSpec(
        "decision_rules", "판단 기준",
        "비교 키, 일치·불일치 조건, 허용 오차, 계산식, 분기 기준",
        "판단 기준을 구체적으로 알려 주세요. 무엇을 비교하고, 어떤 조건이면 정상·예외인지, 허용 오차가 있는지요.",
        "모호한 판단 기준은 개발 중 가장 자주 막히는 부분입니다.",
        "거래일자+금액이 모두 같으면 정상, 금액 차이 100원 이하는 정상 처리",
        "blocking",
    ),
    ChecklistSpec(
        "exception_handling", "예외 처리",
        "예외별 감지 조건, 처리 방법(건너뛰기·재시도·사람 이관), 이관 방식",
        "예외 상황마다 어떻게 알아채고 어떻게 처리해야 하나요? 사람에게 넘길 때 방식도 알려 주세요.",
        "예외 처리 방법이 없으면 봇이 멈추거나 잘못 처리합니다.",
        "파일이 비면 1회 재조회 후 담당자 메일, 불일치 건은 별도 시트로 분리해 담당자 확인",
        "blocking",
    ),
    ChecklistSpec(
        "notification", "결과·오류 알림",
        "완료·오류 시 알림 대상, 채널(메일·메신저), 포함 내용",
        "작업이 끝나거나 실패했을 때 누구에게 어떤 방법으로 알려야 하나요?",
        "운영 중 장애 대응과 결과 확인 책임을 정해야 합니다.",
        "완료 시 팀 메일, 오류 시 담당자와 RPA 운영자 메일",
        "important",
    ),
    ChecklistSpec(
        "volume_time", "처리량·소요시간",
        "월·일 처리 건수, 건당·회당 소요시간, 피크 시기",
        "처리 건수(월·일)와 사람이 할 때 건당 또는 회당 걸리는 시간, 몰리는 시기를 알려 주세요.",
        "실행 시간 설계와 기대효과 산정에 필요합니다.",
        "일 평균 300건, 월말 1,200건, 사람 처리 회당 90분",
        "important",
    ),
    ChecklistSpec(
        "test_environment", "테스트 환경·데이터",
        "테스트 서버·계정, 운영 데이터 사용 가능 여부, 테스트용 샘플",
        "개발·테스트에 쓸 수 있는 테스트 환경이나 계정, 데이터가 있나요?",
        "운영 시스템만 있으면 테스트 방식과 일정이 달라집니다.",
        "테스트 서버 없음, 운영 조회 권한으로 읽기 전용 테스트 가능",
        "important",
    ),
    ChecklistSpec(
        "data_security", "개인정보·보안",
        "개인정보·민감정보 포함 여부, 마스킹, 보관·삭제 기준, 보안 승인 필요 여부",
        "처리 자료에 개인정보·민감정보가 있나요? 마스킹이나 보관 기준, 보안 승인 절차가 있다면 알려 주세요.",
        "개인정보가 있으면 처리 위치·로그·보관 방식이 달라집니다.",
        "계좌번호 포함, 결과 파일 30일 보관 후 삭제, 정보보호팀 승인 필요",
        "important",
    ),
)

DEV_CHECKLIST_KEYS: tuple[str, ...] = tuple(spec.key for spec in DEV_CHECKLIST)
CHECKLIST_BY_KEY = {spec.key: spec for spec in DEV_CHECKLIST}


def checklist_prompt_guide() -> str:
    """Extraction guidance listing every item the analyst must assess."""

    lines = [f"- {spec.key} ({spec.label}): {spec.scope}" for spec in DEV_CHECKLIST]
    return "\n".join(lines)
