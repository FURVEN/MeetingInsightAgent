# 다과제 RPA 인터뷰 분석 PoC 설계

## 1. 입력 전제

한 개의 녹음 또는 전사문 안에서 여러 RPA 과제를 순서대로 설명한다. 사용자가 과제 후보를 선택하는 방식이 아니라, 설명된 전체 과제를 자동으로 분리하고 각 과제를 독립적으로 분석하는 것이 목표다.

```text
첫 번째 과제 설명
→ 절차, 시스템, 입력·출력, 예외

두 번째 과제 설명
→ 절차, 시스템, 입력·출력, 예외

세 번째 과제 설명
→ 절차, 시스템, 입력·출력, 예외
```

## 2. 전체 Workflow

```text
음성 또는 전사문
→ 전사문 검증
→ 전체 과제 구간 분리 Agent
→ T01, T02, ... 순서와 원문 구간 확정
→ 과제별 RPA 업무분석서 생성
→ 과제별 결정적 검증
→ 과제별 Reviewer Agent
   ├─ 전부 승인 → 통합 Markdown
   ├─ 원문 근거 수정 → 재검증
   └─ 누락 있음 → 과제별 질문 화면
                      ↓
                   사용자 답변
                      ↓
                   해당 과제에만 반영
                      ↓
                   과제별 재검토
→ 선택적 Notion 게시
   └─ 통합 Markdown 페이지 1개
```

## 3. 과제 분리 기준

- “첫 번째 과제”, “다음 업무” 같은 명시적 경계를 우선한다.
- 업무 목적, 시작 조건, 담당 역할, 사용 시스템 또는 결과물이 달라지면 별도 과제인지 판단한다.
- 한 과제 안의 세부 단계와 예외는 독립 과제로 과도하게 분리하지 않는다.
- 원문에 설명된 과제를 누락하거나 서로 독립적인 과제를 합치지 않는다.
- 과제 ID는 등장 순서대로 `T01`, `T02` 형식으로 코드가 다시 부여한다.
- PoC 기본 한도는 한 입력당 10개이며 `MAX_RPA_TASKS`로 설정한다.

## 4. 핵심 스키마

```python
class RpaTaskSegment(BaseModel):
    task_id: str
    order: int
    task_name: str
    source_text: str
    segmentation_reason: str


class RpaTaskBatch(BaseModel):
    title: str
    shared_context: list[str]
    tasks: list[RpaTaskSegment]


class RpaBusinessAnalysisBatch(BaseModel):
    title: str
    shared_context: list[str]
    task_segments: list[RpaTaskSegment]
    reports: list[RpaBusinessAnalysisReport]
```

`task_segments`와 `reports`는 같은 순서로 1:1 대응하며 Pydantic 검증으로 개수가 다르면 실패한다.

## 5. 과제별 분석 원칙

- 각 과제는 해당 `source_text`와 공통 맥락만 사용해 분석한다.
- 다른 과제의 시스템, 절차, 담당자와 예외를 섞지 않는다.
- 과제별로 별도 Structured Output 호출을 수행한다.
- 한 과제의 생성 실패가 발생하면 현재 PoC는 전체 배치를 실패 처리한다.
- 결과는 하나의 통합 Markdown 안에 과제 목록과 과제별 상세 절을 순서대로 출력한다.

## 6. Reviewer와 추가 질문

- 각 과제를 독립적으로 검토한다.
- 질문에는 `task_id`를 붙이고 답변 키는 `T01.field_name` 형식으로 만든다.
- 한 과제당 영향이 큰 질문을 최대 3개까지 화면에 표시한다.
- 화면에서는 `T01 · 과제명`처럼 과제별로 묶어 보여준다.
- 사용자 답변은 해당 과제의 분석서에만 반영한다.
- 모든 과제의 평균 완성도를 배치 완성도 점수로 표시한다.
- 한 과제라도 `blocking` 항목이 남으면 Notion 자동 게시를 차단한다.

## 7. Notion PoC 출력

검토가 완료된 다과제 분석은 다음 구조로 게시한다.

```text
통합 RPA 분석 페이지 1개
├─ 과제 수와 과제 목록
├─ T01 상세 분석
├─ T02 상세 분석
└─ T03 상세 분석
```

현재 PoC는 동일한 Notion data source에 빈 페이지 하나를 생성하고, 완성된 통합 Markdown 전체를 공식 Markdown 콘텐츠 API의 `replace_content`로 입력한다. 생성된 페이지 URL 하나를 화면에 표시한다.

## 8. 구현 파일

| 파일 | 책임 |
|---|---|
| `schemas.py` | 과제 구간, 과제 묶음, 다과제 분석 결과 |
| `prompts.py` | 과제 분리 및 과제별 분석 프롬프트 |
| `nodes/report_generation.py` | 과제 분리와 과제별 Structured Output 생성 |
| `nodes/report_validation.py` | 과제별 결정적 검증 |
| `nodes/rpa_review.py` | 과제별 Reviewer와 답변 반영 |
| `renderer.py` | 통합 Markdown과 과제별 절 렌더링 |
| `integrations/notion.py` | 통합 Markdown 단일 Notion 페이지 생성 |
| `app.py` | 과제 수, 과제별 질문, Notion 링크 표시 |

## 9. 테스트 완료 조건

- 한 입력에서 2개 과제를 순서대로 분리한다.
- 과제 ID가 `T01`, `T02`로 정규화된다.
- 과제 수만큼 RPA 분석서와 Reviewer 호출이 실행된다.
- 통합 Markdown에 모든 과제가 포함된다.
- 질문과 답변이 정확한 과제 ID에 매핑된다.
- 질문 대기 상태에서는 Notion을 호출하지 않는다.
- 게시 시 통합 Markdown 페이지 1개를 생성한다.
- 음성 입력과 기존 전사문 입력 모두 같은 다과제 경로를 사용한다.

## 10. PoC 제한

- 과제 분리 경계를 사용자가 직접 합치거나 나누는 편집 화면은 없다.
- 과제별 일부 성공을 저장하고 실패한 과제만 재시도하지 않는다.
- 매우 긴 전사문을 chunk 단위로 분할·병합하지 않는다.
- 공통 질문 자동 병합은 하지 않고 과제별 질문으로 표시한다.
- 실제 Notion data source 스키마와 템플릿 자동 탐색은 하지 않는다.
