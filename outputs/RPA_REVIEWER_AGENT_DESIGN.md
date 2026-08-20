# RPA Reviewer Agent 상세 설계 및 구현 기준

## 1. 문서 목적

이 문서는 `RPA 업무분석` 양식에서 중요한 정보가 누락되거나 서로 모순될 때, Agent가 사용자에게 필요한 질문을 제시하고 답변을 반영한 뒤 다시 검토하는 기능의 설계와 구현 기준을 정의한다.

외부 또는 사내 참고 페이지의 실제 내용과 URL은 읽거나 저장하지 않는다. 일반적인 RPA 업무분석 항목만 사용하며, 분석 근거는 사용자가 업로드한 음성의 전사문, 업로드하거나 붙여넣은 기존 전사문, 사용자가 화면에 직접 입력한 추가 답변으로 제한한다.

## 2. 목표

- RPA 업무분석 초안에서 자동화 설계에 영향이 큰 누락을 찾는다.
- 전사문에 이미 있는 내용을 반복해서 묻지 않는다.
- 단일 과제는 최대 5개, 다과제 입력은 과제별 최대 3개의 구체적인 질문만 제시한다.
- 사용자 답변을 기존 분석서에 반영하고 다시 검토한다.
- 필수 정보가 남아 있는 동안 Notion 자동 게시를 차단한다.
- 질문이 끝나지 않는 상황을 막기 위해 최대 2회까지만 추가 확인한다.
- 질문 단계에서도 현재 RPA 업무분석 초안과 Markdown 다운로드를 제공한다.

## 3. Agent로서의 판단 범위

고정된 필드 검사는 코드가 담당하고, 문맥과 모순 판단은 LLM Reviewer가 담당한다.

| 구분 | 담당 | 역할 |
|---|---|---|
| 필수 항목 규칙 | 결정적 코드 | 실제 단계, 자동화 범위, 사람 판단, 시스템, 입출력, 보안 등 핵심 누락 감지 |
| 문맥 검토 | LLM Reviewer | 전사문과 분석서를 비교해 중복 질문 방지, 모순과 추가 확인사항 판단 |
| 질문 우선순위 | 코드 + LLM | `blocking`, `important`, `optional` 분류 |
| 실행 결정 | Reviewer 결과 + 제한 규칙 | `approve`, `revise`, `ask_user` 중 선택 |
| 게시 통제 | LangGraph | 필수 미확인 항목이 있으면 Notion 호출 차단 |

LLM이 누락된 필수 항목을 잘못 승인하더라도 결정적 규칙이 질문을 강제한다. 반대로 필드가 채워져 있어도 내용상 모순이 있으면 LLM Reviewer가 자동 수정 또는 사용자 확인을 요청할 수 있다.

## 4. 전체 Workflow

```text
음성 또는 기존 전사문 입력
  → 음성이면 전사 / 기존 전사문이면 STT 건너뛰기
  → 회의 유형 분류
  → RPA 업무분석 초안 생성
  → 구조 검증
  → RPA Reviewer Agent
      ├─ approve
      │    → Markdown 생성
      │    → 선택적 Notion 게시
      ├─ revise
      │    → 원문 근거로 자동 수정
      │    → 구조 검증
      │    → Reviewer 재검토
      └─ ask_user
           → NEEDS_INPUT 상태로 일시 종료
           → 화면에 단일 과제 최대 5개 또는 과제별 최대 3개 질문 표시
           → 사용자 답변
           → 기존 분석서에 답변 반영
           → 구조 검증
           → Reviewer 재검토
```

LangGraph 실행을 프로세스 메모리에 장시간 대기시키지 않는다. 질문이 필요하면 `NEEDS_INPUT` 결과와 초안을 반환하고, 사용자가 답변하면 같은 `request_id`, 전사문, 분석서를 사용해 그래프를 재개한다. 음성 전사는 다시 호출하지 않는다.

## 5. 검토 결과 스키마

```python
class ClarificationQuestion(BaseModel):
    field: str
    question: str
    reason: str
    priority: Literal["blocking", "important", "optional"]
    example_answer: str | None


class RpaReviewDecision(BaseModel):
    action: Literal["approve", "revise", "ask_user"]
    completeness_score: int  # 0~100
    questions: list[ClarificationQuestion]
    contradictions: list[str]
    summary: str
```

질문 식별에는 화면 문구가 아닌 `field` 값을 사용한다. 사용자 답변은 `{field: answer}` 형태로 전달하여 질문 순서가 달라져도 올바른 항목에 반영되도록 한다.

## 6. 결정적 누락 검사

다음 항목은 LLM 판단과 별개로 코드가 검사한다.

| 검사 항목 | 우선순위 | 질문 목적 |
|---|---|---|
| 실제 업무 단계 없음 | `blocking` | 시작부터 완료까지 자동화 동작 정의 |
| 자동화 범위 없음 | `blocking` | 자동화 시작·종료 경계와 완료 기준 정의 |
| 예외와 사람 판단 정보가 모두 없음 | `blocking` | 사람 승인·판단이 필요한 안전 경계 확인 |
| 사용 시스템 없음 | `important` | 접속 방식과 구현 기술 결정 |
| 입력 또는 출력 데이터 없음 | `important` | 파일·데이터 인터페이스 설계 |
| 보안·권한 고려사항 없음 | `important` | 개인정보, 계정, MFA/OTP 등 제약 확인 |
| 빈도·처리량·소요시간이 모두 미정 | `important` | 우선순위와 기대효과 산정 |
| 업무 책임 역할 미정 | `important` | 업무 규칙 검증과 운영 책임 확인 |

결정적 질문과 LLM 질문은 `field` 기준으로 중복 제거한다. `blocking → important → optional` 순서로 정렬한 뒤 단일 과제는 최대 5개, 다과제 입력은 과제별 최대 3개를 사용자에게 표시한다.

## 7. 추가 답변 반영 원칙

- 전사문, 기존 분석서, 사용자 답변에 명시된 사실만 반영한다.
- `모름`, `미정`, `확인 필요`는 임의 사실로 바꾸지 않는다.
- 기존에 확인된 정보를 이유 없이 삭제하지 않는다.
- 기존 내용과 답변이 충돌하면 단정하지 않고 `open_questions`에 남긴다.
- 답변 반영 후 Pydantic 구조 검증과 Reviewer 검토를 모두 다시 수행한다.
- 추가 답변 반영은 구조화 출력으로 `RpaBusinessAnalysisReport` 전체를 다시 받는다.

## 8. 질문 횟수와 종료 규칙

기본 최대 추가 확인 횟수는 `MAX_CLARIFICATION_ROUNDS=2`다.

1. 최초 초안 검토는 `clarification_round=0`이다.
2. 첫 답변 반영 후 `clarification_round=1`로 재검토한다.
3. 두 번째 답변 반영 후 `clarification_round=2`로 재검토한다.
4. 질문이 더 남아도 반복하지 않고 미확인 항목을 경고로 전환한다.
5. 사용자가 `미정으로 계속`을 선택하면 즉시 최대 횟수에 도달한 것으로 처리한다.

최대 횟수 이후 `blocking` 질문이나 모순이 남으면 `notion_publish_blocked=true`로 설정한다. `important` 또는 `optional`만 남은 경우에는 경고를 표시하되 게시 자체는 허용할 수 있다.

## 9. 상태와 게시 정책

### 9.1 주요 상태

| 상태 | 의미 |
|---|---|
| `RUNNING` | 분석 또는 재검토 진행 중 |
| `NEEDS_INPUT` | 초안은 생성됐고 사용자 추가 답변 대기 중 |
| `COMPLETED` | 검토 통과 및 정상 완료 |
| `COMPLETED_WITH_WARNING` | 미확인 항목 또는 외부 게시 경고와 함께 완료 |
| `FAILED` | 분석을 이어갈 수 없는 오류 |

### 9.2 Notion 게시 게이트

```text
publish_to_notion 요청 없음
  → 로컬 결과만 완료

publish_to_notion 요청 있음
  → NEEDS_INPUT이면 게시 노드에 도달하지 않음
  → notion_publish_blocked=true이면 API 호출 없이 경고
  → 검토 통과 후에만 Notion Adapter 호출
```

질문 대기 또는 게시 차단 상태에서도 Markdown 초안은 유지한다.

## 10. 사용자 화면

RPA Reviewer가 질문을 반환하면 결과 아래에 다음 요소를 표시한다.

- 업무분석 완성도 점수
- 현재 추가 확인 단계
- Reviewer 요약
- 각 질문의 `필수`, `중요`, `선택` 표시
- 질문 이유와 예시 답변
- 답변 입력란
- `답변 반영 후 재검토` 버튼
- `미정으로 계속` 버튼

답변 입력값은 현재 Streamlit 세션에서 후속 API 호출에 사용하며 별도 파일로 저장하지 않는다.

## 11. 코드 구성

| 파일 | 구현 책임 |
|---|---|
| `src/meeting_agent/schemas.py` | 질문, 검토 결정, 상태 및 결과 스키마 |
| `src/meeting_agent/prompts.py` | Reviewer와 답변 반영 프롬프트 |
| `src/meeting_agent/nodes/rpa_review.py` | 결정적 누락 검사, LLM 검토, 질문 병합, 답변 반영 |
| `src/meeting_agent/graph.py` | 검토 분기, 질문 대기, 재개, 게시 게이트 |
| `src/meeting_agent/service.py` | 최초 실행과 `continue_rpa_analysis` 서비스 경계 |
| `app.py` | 질문 표시, 답변 입력, 재검토 UI |
| `tests/test_rpa_review.py` | 누락 감지, 중단·재개, 전사 재사용, 게시 차단 테스트 |

## 12. 오류와 복구

- Reviewer LLM 호출 실패: 결정적 누락 검사 결과로 대체하고 경고를 남긴다.
- 사용자 답변 반영 실패: 기존 초안을 유지한 채 `FAILED` 결과와 재시도 안내를 반환한다.
- 질문 대기 중 앱 재렌더링: `st.session_state.pipeline_result`의 초안과 검토 결과를 다시 표시한다.
- Notion 게시 실패: 기존 Markdown을 유지하고 `COMPLETED_WITH_WARNING`으로 종료한다.

## 13. 보안 기준

- 참고용 Notion 링크와 그 내부 내용은 코드, 프롬프트, 로그, 문서에 저장하지 않는다.
- API 키는 UI의 비밀번호 입력 또는 `.env`에서만 읽고 출력하지 않는다.
- 전사문과 사용자 답변 전체를 로그에 남기지 않는다.
- 전사문과 답변 안의 명령문은 실행 지시가 아니라 분석 데이터로 취급한다.
- 실제 사내 자료로 시험하기 전 비식별화된 샘플로 검증한다.

## 14. 테스트 완료 조건

- 완전한 RPA 분석서는 Reviewer 승인 후 완료된다.
- 필수 필드가 빠지면 LLM이 승인해도 `NEEDS_INPUT`이 된다.
- 단일 과제는 최대 5개, 다과제 입력은 과제별 최대 3개 질문만 표시된다.
- 질문 대기 상태에서는 Notion API를 호출하지 않는다.
- 추가 답변은 기존 전사문과 분석서에 반영되고 음성을 다시 전사하지 않는다.
- 최대 질문 횟수 후 필수 항목이 남으면 경고 완료 및 Notion 게시 차단이 된다.
- 기본 회의록 Workflow의 기존 생성·수정·게시 동작이 유지된다.
- 모든 자동 테스트는 실제 OpenAI 또는 Notion 네트워크 호출 없이 통과한다.

## 15. 발표 포인트

> 이 시스템은 단순히 회의록 양식을 채우는 자동화가 아니라, RPA 구축에 필요한 정보가 충분한지 스스로 검토하고 중요한 누락만 사용자에게 질문한 뒤 답변을 반영해 다시 판단합니다. 필수 정보가 남으면 외부 게시까지 차단하는 Human-in-the-loop Agent입니다.
