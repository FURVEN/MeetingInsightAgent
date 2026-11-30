# Meeting Insight Agent — 코드 상세 설명

작성일: 2026-08-20 · 기준: 리뷰 반영 후 워킹트리 (테스트 66개 통과)

이 문서는 "이 코드가 어떻게 동작하는가"를 처음 보는 사람도 따라갈 수 있게 설명한다.
파일 단위 나열이 아니라 **데이터가 흐르는 순서**대로 설명한다.

---

## 0. 한 문장 요약

> 전사문 하나를 받아서, **역할이 다른 여러 LLM Agent에게 순서대로 시키고**, 그 사이사이에 **코드로 검증**하고, 정보가 모자라면 **사람에게 물어보고 멈췄다가 다시 이어서**, 최종적으로 Markdown 문서를 만든다.

핵심 설계 철학은 하나다.

**"판단은 LLM이, 통제는 코드가."**

LLM은 "이 회의는 무슨 유형인가", "이 업무의 예외는 무엇인가" 같은 **의미 판단**만 한다.
"몇 번까지 재시도할까", "게시해도 되나", "언제 멈출까" 같은 **통제**는 전부 파이썬 코드가 한다.

이게 왜 중요하냐면 — LLM에게 통제까지 맡기면 무한 루프에 빠지거나 비용이 폭주해도 막을 방법이 없다. 이 코드는 그런 일이 구조적으로 불가능하다.

---

## 1. 전체 지도

레이어는 5층이고, **화살표는 한 방향으로만 흐른다.** 아래층은 위층의 존재를 모른다.

```
┌──────────────────────────────────────────────────────────┐
│ app.py                       Streamlit 화면              │
│  - 입력 받기, 결과 그리기, 사람에게 질문 폼 띄우기       │
│  - 비즈니스 로직 없음. 전부 service에 위임               │
└───────────────────────────┬──────────────────────────────┘
                            │ PipelineResult (Pydantic)
┌───────────────────────────▼──────────────────────────────┐
│ service.py                   요청 경계                    │
│  - 진입점 4개, 클라이언트 생성, 예외 → 안전한 메시지     │
│  - "여기서 예외가 밖으로 새어나가지 않는다"              │
└───────────────────────────┬──────────────────────────────┘
                            │ WorkflowState (dict)
┌───────────────────────────▼──────────────────────────────┐
│ workflows/meeting.py         상태 기계                    │
│  - 실행 순서, 분기, 재시도 횟수, 정지점, 게시 차단       │
└──────┬─────────────────────────────────┬─────────────────┘
       │                                 │
┌──────▼───────────────┐        ┌────────▼─────────────────┐
│ workflows/*.py       │        │ agents/ · tools/ ·       │
│ 각 단계의 실제 작업  │        │ integrations/            │
│ (검증 + Agent 호출)  │        │ 외부 세계와 닿는 경계    │
└──────┬───────────────┘        └────────┬─────────────────┘
       │                                 │
┌──────▼─────────────────────────────────▼─────────────────┐
│ schemas.py · prompts.py · renderer.py · config.py         │
│ 데이터 모양 · 프롬프트 문구 · Markdown 변환 · 설정        │
└──────────────────────────────────────────────────────────┘
```

**읽는 순서 추천**: `schemas.py` → `workflows/meeting.py` → `service.py` → 나머지
데이터 모양을 먼저 알아야 나머지가 읽힌다.

---

## 2. 뼈대: 두 개의 데이터 그릇 (`schemas.py`)

이 코드에서 가장 헷갈리는 부분부터 짚는다. **비슷해 보이는 그릇이 두 개** 있다.

### 2.1 `WorkflowState` — 작업 중인 메모장 (`schemas.py:341`)

```python
class WorkflowState(TypedDict, total=False):
    transcript: str
    classification: MeetingClassification
    report: GeneratedReport
    retry_count: int
    ...
```

- **`TypedDict`** = 그냥 파이썬 `dict`인데, 타입 검사기에게 "이런 키들이 들어간다"고 알려주는 것.
- **`total=False`** = 모든 키가 선택 사항. 파이프라인 초반엔 `report`가 아직 없고, 나중에 생긴다.
- 런타임 검증은 **하지 않는다.** 그래서 빠르고, 중간 단계에서 반쯤 채워진 상태를 자연스럽게 표현한다.
- **워크플로 내부에서만 쓴다.** 밖으로 나가지 않는다.

### 2.2 `PipelineResult` — 밖으로 내보내는 완성품 (`schemas.py:371`)

```python
class PipelineResult(BaseModel):
    request_id: str
    status: PipelineStatus
    report: GeneratedReport | None = None
    ...
```

- **`BaseModel`** = Pydantic. 값이 실제로 들어올 때 **검증한다.**
- 화면(`app.py`)이 보는 건 오직 이것뿐이다.

### 2.3 왜 두 개로 나눴나 — 이게 핵심

| | `WorkflowState` | `PipelineResult` |
|---|---|---|
| 정체 | 작업용 메모장 | 완성된 결과물 |
| 담긴 것 | `audio_path`, `validation_errors`, `clarification_answers` 등 **내부 사정** | 사용자가 봐도 되는 것만 |
| 검증 | 없음 (빠름) | Pydantic 검증 |

`WorkflowState`에는 `audio_path`(서버 내부 파일 경로) 같은 게 들어 있다. 이걸 그대로 화면에 넘기면 내부 경로가 노출된다. `service.py:77`의 `_result_from_state`가 **필요한 필드만 골라 옮기는 관문** 역할을 한다.

```python
def _result_from_state(request_id: str, state: WorkflowState) -> PipelineResult:
    return PipelineResult(
        request_id=request_id,
        status=state.get("status", PipelineStatus.FAILED),
        transcript=state.get("transcript"),
        ...
    )
```

`state.get(...)`을 쓰는 이유: 파이프라인이 중간에 실패하면 그 키가 아예 없을 수 있다. `state["transcript"]`였다면 `KeyError`로 죽는다.

### 2.4 보고서 모델 3형제

```python
GeneratedReport = MeetingReport | RpaBusinessAnalysisReport | RpaBusinessAnalysisBatch
```

| 모델 | 언제 |
|---|---|
| `MeetingReport` | 「기본 회의록」 선택 시 |
| `RpaBusinessAnalysisReport` | **RPA 과제 1건**의 분석서 |
| `RpaBusinessAnalysisBatch` | 과제 여러 건을 묶은 것 |

**중요한 사실**: RPA 양식을 고르면 최종 `report`는 **항상 `RpaBusinessAnalysisBatch`**다. 과제가 1개여도 그렇다 (`report_generation.py:96-114`).

그럼 `RpaBusinessAnalysisReport`는 언제 단독으로 쓰이나? **Batch 안의 원소로만** 존재한다. 그리고 뒤에 나올 `review_rpa_completeness`가 batch를 풀어서 원소 하나씩 처리할 때 쓴다.

### 2.5 Pydantic 검증이 하는 일 두 가지

```python
class ActionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: str = Field(min_length=1)
    owner: str = "미정"

    @field_validator("owner", "due_date", mode="before")
    @classmethod
    def normalize_unknown(cls, value: object) -> str:
        if value is None or not str(value).strip():
            return "미정"
        return str(value).strip()
```

1. **`extra="forbid"`** — 스키마에 없는 필드가 오면 거부. LLM이 멋대로 필드를 지어내는 걸 막는다.
2. **`mode="before"` 검증기** — 값이 들어오기 **전에** 가로채서 고친다. LLM이 `owner`를 `null`이나 `""`로 주면 자동으로 `"미정"`이 된다. 덕분에 뒷단 코드에 `if owner is None:` 같은 방어 코드를 안 써도 된다.

`extra="forbid"`에는 숨은 효과가 하나 더 있다. `GeneratedReport`는 세 모델의 유니온인데, Pydantic이 "이 데이터가 셋 중 뭐지?"를 판단할 때 `extra="forbid"` 덕분에 **서로 헷갈리지 않는다.** `MeetingReport`에 RPA 필드를 넣으려 하면 거부되므로 자동으로 구분된다.

---

## 3. LLM을 부르는 유일한 문 (`agents/runtime.py`)

이 프로젝트에서 **LLM 호출은 딱 한 군데서만 일어난다.** 89줄짜리 이 파일이다.

### 3.1 `AgentRunner` — 계약서 (`runtime.py:28`)

```python
class AgentRunner(Protocol):
    def run(
        self,
        agent: Agent[None],
        prompt: str,
        output_type: type[StructuredOutput],
    ) -> StructuredOutput: ...
```

`Protocol`은 **"이 모양의 `run` 메서드만 있으면 뭐든 받아준다"**는 뜻이다. 자바의 인터페이스와 비슷하지만 **상속이 필요 없다** (구조적 타이핑).

이것 하나 때문에 생기는 효과:

- 프로덕션에서는 `OpenAIAgentRunner`(진짜 API 호출)
- 테스트에서는 `FakeOpenAI`(미리 정한 값을 순서대로 반환)
- **워크플로 코드는 둘을 구분하지 못한다.** 그래서 전체 테스트 66개가 API 키 없이, 돈 한 푼 안 쓰고 돈다.

### 3.2 `OpenAIAgentRunner.run` — 실제 호출 (`runtime.py:61`)

```python
def run(self, agent, prompt, output_type):
    started = perf_counter()                    # ① 시간 재기 시작
    result = Runner.run_sync(
        agent, prompt,
        max_turns=1,                            # ② 한 번만 주고받기
        run_config=self._run_config,
    )
    duration_ms = round((perf_counter() - started) * 1000)
    usage = result.context_wrapper.usage        # ③ 토큰 사용량
    self._metrics.append(AgentCallMetric(...))  # ④ 기록 누적
    output = result.final_output
    if isinstance(output, output_type):         # ⑤ 타입 확인
        return output
    return cast(StructuredOutput, output_type.model_validate(output))
```

- **② `max_turns=1`** — 이 Agent들은 도구를 쓰지 않는다. 프롬프트 주면 구조화된 답 하나를 돌려주고 끝. 그래서 여러 턴을 돌 이유가 없다. 실수로 루프를 도는 것도 막는다.
- **④ `_metrics`** — 리뷰에서 지적됐던 "몇 초 걸리고 토큰 얼마 썼는지 모른다"를 해결한 부분. 호출할 때마다 Agent 이름·모델·소요시간·토큰을 쌓는다.
- **⑤** SDK가 이미 올바른 타입을 주면 그대로, 아니면 한 번 더 검증. 안전벨트다.

> **주의할 계약**: `_metrics`는 **runner 인스턴스에 누적**된다. `service.py`가 요청마다 새 runner를 만들기 때문에 정상 동작한다. 같은 runner를 두 요청에 재사용하면 두 번째 요청에 첫 번째 기록이 섞여 들어온다.

### 3.3 타임아웃 (`runtime.py:50`)

```python
self._run_config = RunConfig(
    model_provider=OpenAIProvider(api_key=api_key),
    model_settings=ModelSettings(timeout=timeout_seconds),   # ← 기본 120초
    trace_include_sensitive_data=False,                       # ← 회의 내용 로그 제외
)
```

`timeout`이 없으면 응답이 안 오는 호출 하나에 화면이 영원히 멈춘다. `.env`의 `OPENAI_TIMEOUT_SECONDS`로 조절한다.

### 3.4 `model_settings_for` (`runtime.py:19`)

```python
FAST_REASONING_EFFORTS = {"gpt-5.6-terra": "none", "gpt-5.4": "none", "gpt-6.1-sol": "low", "gpt-5.6-sol": "none"}
```

이 작업은 구조화 추출이라 깊은 추론이 필요 없어서, 모델마다 지원하는 가장 낮은 effort로 고정한다. 빠르고 싸다. PoC 기준값이다.

- 지정하지 않으면 `gpt-6.1-sol`은 `medium`으로 동작한다.
- 기본 모델 `gpt-5.6-terra`는 `minimal`만 400으로 거부하고 `none`을 받는다. 지정하지 않으면 `medium`으로 동작하므로 `none`을 명시한다(2026-11-30 확인).
- `gpt-5.4`(선택지에서 뺀 이전 기본값)는 `none`을 받고 지정하지 않아도 `none`이다. 검증된 값이라 표에 남겨 둔다.
- 값이 `None`인 항목은 선택할 수 있지만 지원 effort를 아직 확인하지 않은 모델이라는 뜻이며, effort를 보내지 않는다.
- 표의 키는 정확한 ID와 날짜 스냅샷(`gpt-5.4-2026-03-05`)에만 적용된다. `gpt-5.4-mini`·`-pro`는 다른 모델이라 따로 항목이 필요하다.
- `gpt-6.1-sol`은 `none`·`minimal`을 HTTP 400으로 거부하므로 `low`를 쓴다(2026-11-27 API 확인).
- 표에 없는 모델은 reasoning 값을 보내지 않고 API 기본값에 맡긴다. 지원 여부를 확인하지 않은 값을 보내 400이 나는 것을 막기 위해서다.
- 화면 선택 모델(`CHAT_MODELS`)을 추가할 때는 이 표에도 항목(검증된 값 또는 검증 대기 `None`)을 넣어야 하며, `tests/test_ai_nodes.py`가 이를 검사한다.

### 3.5 Agent = 프롬프트 + 출력 스키마 (`agents/reporters.py:23`)

```python
def _agent(name, instructions, model, output_type) -> Agent[None]:
    return Agent(
        name=name,
        instructions=instructions,      # 시스템 프롬프트 (prompts.py에서 가져옴)
        model=model,
        model_settings=model_settings_for(model),
        output_type=output_type,        # ← Pydantic 모델
    )
```

`output_type`을 주면 SDK가 알아서 **"이 JSON 스키마대로만 답해"**를 모델에게 강제한다. 그래서 응답 파싱 코드가 아예 없다. 이 프로젝트에 `json.loads()`가 한 줄도 없는 이유다.

Agent는 총 7종이고, 전부 이 `_agent` 한 줄로 만들어진다.

| Agent | 하는 일 | 출력 타입 |
|---|---|---|
| Meeting Classifier | 회의 유형 판정 | `MeetingClassification` |
| RPA Task Segmenter | 과제 경계 분리 | `RpaTaskBatch` |
| Meeting Report Writer | 회의록 작성 | `MeetingReport` |
| RPA Business Analyst | 과제 1건 분석 | `RpaBusinessAnalysisReport` |
| RPA Completeness Reviewer | 누락 검토·질문 생성 | `RpaReviewDecision` |
| RPA Answer Enricher | 사용자 답변 반영 | `RpaBusinessAnalysisReport` |
| Report Validation Reviser | 검증 오류 수정 | (호출 시 지정) |

마지막 Reviser만 `output_type`을 인자로 받는다. 회의록도 고치고 RPA batch도 고쳐야 하기 때문이다.

---

## 4. 심장부: `MeetingWorkflow` (`workflows/meeting.py`)

270줄. 이 파일만 이해하면 전체가 이해된다.

### 4.1 `_apply` — 모든 변화가 지나가는 관문 (`meeting.py:64`)

```python
def _apply(self, state: WorkflowState, changes: dict) -> None:
    state.update(changes)
    step = changes.get("current_step")
    if step and self.progress_callback:
        self.progress_callback(str(step))
```

**이 4줄이 전체 설계를 좌우한다.**

각 단계 함수(`validate_transcript`, `classify_meeting` 등)는 상태를 **직접 고치지 않는다.** 대신 "이렇게 바꿔주세요"라는 `dict`를 **반환**한다. 그 dict를 `_apply`가 받아서 반영한다.

```python
# classification.py — 상태를 건드리지 않고 dict만 돌려줌
return {
    "classification": classification,
    "current_step": "classified",
}
```

얻는 것 3가지:

1. **각 단계를 단독 테스트할 수 있다.** dict 하나 넣고 dict 하나 받으면 끝이라 `MeetingWorkflow` 없이도 테스트된다.
2. **진행상황 보고가 공짜다.** `current_step`만 넣으면 화면에 "✓ 회의 유형 분류 완료"가 뜬다. 각 단계가 Streamlit을 알 필요가 없다.
3. **상태 변경 지점이 한 곳뿐이다.** 버그 추적 시 여기만 보면 된다.

> **경고 목록의 관례**: 각 단계가 `warnings`를 반환할 때는 **기존 목록을 읽어서 새 항목을 붙인 전체 목록**을 돌려준다 (`[*state.get("warnings", []), 새경고]`). `_apply`가 `dict.update`라 통째로 덮어쓰기 때문이다. 새 항목만 반환하면 이전 경고가 사라진다. 새 단계를 추가할 때 꼭 지켜야 할 규칙이다.

### 4.2 `run` — 큰 줄기 (`meeting.py:230`)

```python
def run(self, initial_state: WorkflowState) -> WorkflowState:
    state = initial_state.copy()                        # ① 원본 보호

    if state.get("resume_rpa_review", False):           # ② 재개 경로
        self._apply(state, enrich_rpa_report(...))
        return self._analyze_report(state)

    if state.get("input_mode") == InputMode.AUDIO:      # ③ 음성만
        self._apply(state, validate_input(state))
        self._apply(state, transcribe_audio(...))

    if not self._validate_transcript(state):            # ④ 관문
        return state

    self._apply(state, classify_meeting(...))           # ⑤
    if state.get("report_template") == ReportTemplate.RPA_BUSINESS_ANALYSIS:
        self._apply(state, segment_rpa_tasks(...))      # ⑥ RPA만
    self._apply(state, generate_report(...))            # ⑦
    return self._analyze_report(state)                  # ⑧ 검증 루프
```

**② 재개 경로**가 맨 위에 있는 게 포인트다. 사람에게 질문하고 멈췄다가 다시 시작할 때, **전사와 분류를 다시 하지 않는다.** 이미 만들어둔 결과를 이어받아 답변 반영부터 시작한다. 돈과 시간을 아끼는 지점이다.

**④ 관문** — 전사문이 너무 짧으면 여기서 `return`한다. **LLM을 한 번도 부르지 않고** 끝난다. 쓰레기 입력에 돈을 쓰지 않기 위한 방어다. `tests/test_workflow.py`가 `client.responses.calls == []`로 이걸 검증한다.

**③ 음성 분기** — 전사문 입력이면 이 블록을 통째로 건너뛴다. STT 비용 0원.

### 4.3 `_analyze_report` — 검증·재시도·정지 루프 (`meeting.py:174`)

가장 복잡한 함수다. `while True`지만 **무한 루프가 불가능하다.** 이유를 아래에서 설명한다.

```
┌─→ ① validate_report()  ← 규칙 기반 검증 (LLM 아님)
│        │
│        ├─ 오류 있음? ──→ 재시도 여유 있나?
│        │                  ├─ 예 → revise_report() → retry_count += 1 → ┘ (루프)
│        │                  └─ 아니오 → 경고 남기고 종료 ▣
│        │
│        └─ 오류 없음
│             │
│             ├─ 기본 회의록? → Markdown 생성 → 게시/종료 ▣
│             │
│             └─ RPA 양식
│                  │
│                  ② review_rpa_completeness()  ← Reviewer Agent
│                  │
│                  ├─ APPROVE  → Markdown → 게시/종료 ▣
│                  │
│                  ├─ ASK_USER → 질문 라운드 여유 있나?
│                  │              ├─ 예 → NEEDS_INPUT으로 멈춤 ▣ (사람 대기)
│                  │              └─ 아니오 → 경고 전환 → 종료 ▣
│                  │
│                  └─ REVISE   → 재시도 여유 있나?
│                                 ├─ 예 → revise_report() → ┘ (루프)
│                                 └─ 아니오 → 경고 전환 → 종료 ▣
```

**루프가 끝나는 이유**: 루프로 되돌아가는 길은 딱 두 개인데, 둘 다 `revise_report`를 지난다. 그리고 `revise_report`는 반드시 `retry_count`를 1 올린다 (`report_generation.py:148`). `max_report_retries`(기본 1, 최대 3)에 닿으면 두 길이 모두 막힌다. **LLM이 무슨 답을 하든 루프는 유한하다.**

이게 1절에서 말한 "통제는 코드가"의 실제 모습이다.

**두 개의 서로 다른 한도**를 구분해야 한다.

| 한도 | 무엇을 세나 | 기본값 | 소진되면 |
|---|---|---|---|
| `max_report_retries` | 보고서 자동 수정 횟수 | 1 | `reason="revision_limit"` |
| `max_clarification_rounds` | 사람에게 물어본 라운드 | 2 | `reason="clarification_limit"` |

`accept_rpa_review_warnings`(`rpa_review.py:448`)가 `reason`을 받아 메시지를 나눈다. 사용자가 "왜 멈췄지?"를 정확히 알 수 있다.

### 4.4 `_publish_or_finish` — 게시 게이트 (`meeting.py:109`)

Notion 게시 여부를 **4단 관문**으로 판정한다. 순서가 곧 우선순위다.

```python
① 사용자가 게시를 원했나?        → 아니오면 그냥 완료
② 게시가 차단된 상태인가?         → 예면 경고만 남기고 게시 안 함  ★
③ Notion 설정이 갖춰졌나?         → 아니면 경고
④ 실제 게시 시도                  → 실패해도 PublishError만 잡아서 경고
```

**★ ②번이 이 프로젝트의 안전장치다.** 필수 확인사항(`BLOCKING`)이 남아 있거나 모순이 해결되지 않으면 `notion_publish_blocked = True`가 되고, **미완성 분석서가 자동으로 팀 위키에 올라가는 일이 원천 차단된다.**

**④번의 예외 처리**가 중요하다.

```python
except PublishError as exc:
    warnings.append(str(exc))
    self._apply(state, {..., "status": COMPLETED_WITH_WARNING, ...})
    return
```

Notion이 죽어도 **분석 결과는 살아남는다.** 사용자는 여전히 화면에서 보고 Markdown으로 내려받을 수 있다. 부가 기능의 실패가 핵심 기능을 죽이지 않는다.

---

## 5. 각 단계 뜯어보기

### 5.1 입력 검증 (`workflows/input_validation.py`) — 음성만

파일 존재 / 확장자 / 크기(50MB) 를 확인한다. **LLM 이전에, 파일을 읽기도 전에** 막는다.

주목할 점: 확장자를 `path.suffix`가 아니라 **`original_filename`**에서 뽑는다. 서버에 저장된 이름은 `{uuid4}.mp3` 형태라 원본 정보가 없기 때문이다.

### 5.2 음성 전사 (`tools/transcription.py` + `audio_chunking.py`)

OpenAI 전사 API는 **25MB 제한**이 있는데 앱은 50MB까지 받는다. 그 간극을 `audio_chunking.py`가 메운다.

```python
@contextmanager
def audio_parts_for_transcription(audio_path) -> Iterator[list[Path]]:
    if source.stat().st_size <= TRANSCRIPTION_API_MAX_BYTES:
        yield [source]        # 작으면 그대로
        return

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise TranscriptionError("... FFmpeg가 필요합니다 ...")

    with TemporaryDirectory(...) as temporary_directory:
        subprocess.run([ffmpeg, ...])   # 20분 / 모노 / 16kHz / 64kbps mp3로 분할
        yield parts
        # with 블록을 빠져나가면 임시 파일 자동 삭제
```

`@contextmanager`를 쓴 이유가 명확하다. **분할된 조각은 반드시 지워져야 한다.** `with` 블록이 끝나면 `TemporaryDirectory`가 통째로 정리하므로, 예외가 나도 회의 음성 조각이 디스크에 남지 않는다.

전사 쪽(`transcription.py:12`)에서 눈여겨볼 것:

```python
if index and transcript_parts:
    request["prompt"] = transcript_parts[-1][-1000:]
```

두 번째 조각부터는 **직전 조각의 마지막 1000자를 힌트로 넘긴다.** 20분 경계에서 문맥이 끊겨 고유명사가 엉뚱하게 전사되는 걸 줄인다.

### 5.3 전사문 검증 (`workflows/transcript_validation.py`)

두 가지를 본다.

1. **길이** — `min_transcript_length`(기본 30자) 미만이면 `transcript_valid = False` → 파이프라인 중단.
2. **반복 탐지** — 문장 단위로 쪼개서, 같은 문장이 **60% 이상**이면 경고.

```python
segments = _normalized_segments(transcript)
if len(segments) >= 3:
    _, most_common_count = Counter(segments).most_common(1)[0]
    if most_common_count / len(segments) >= 0.6:
        warnings.append("같은 문장이 과도하게 반복되어 ...")
```

STT가 무음 구간에서 같은 말을 반복 출력하는 실패 모드를 잡는 것이다. 여기서 걸러내지 않으면 LLM이 쓰레기를 진지하게 분석하고 그럴듯한 회의록을 지어낸다.

주의: 반복은 **경고일 뿐 중단이 아니다.** 실패시킬 만큼 확실한 신호가 아니라고 판단한 것이다.

### 5.4 회의 유형 분류 (`workflows/classification.py`)

```python
for _ in range(2):                        # 최대 2번 시도
    try:
        classification = _parse_classification(...)
        return {"classification": classification, ...}
    except (ValidationError, ValueError, TypeError, AttributeError) as exc:
        last_parse_error = exc            # 구조 오류 → 재시도
    except Exception as exc:
        raise ClassificationError(...)    # API 오류 → 즉시 포기

# 2번 다 실패 → '기타'로 진행
return {
    "classification": MeetingClassification(meeting_type=OTHER, confidence=0.0, ...),
    "warnings": [...],
}
```

**예외를 두 종류로 나눈 게 핵심이다.**

- **구조 오류**(모델이 스키마를 안 지킴) → 다시 시켜보면 될 수 있다 → 재시도
- **API 오류**(키 틀림, 네트워크) → 재시도해도 똑같다 → 즉시 실패

그리고 2번 다 실패해도 **파이프라인을 죽이지 않는다.** '기타'로 분류하고 경고를 남기며 계속 간다. 회의 유형은 있으면 좋지만 없어도 회의록은 쓸 수 있기 때문이다. **어떤 실패를 치명적으로 볼지 판단한 결과**다.

프롬프트 쪽(`prompts.py:77`)에 절약 장치가 있다.

```python
CLASSIFICATION_MAX_CHARS = 4_000

if len(transcript) > CLASSIFICATION_MAX_CHARS:
    sampled_transcript = f"{transcript[:3000]}\n...[분류용 전사문 중략]...\n{transcript[-1000:]}"
```

유형 판단에 전문이 필요 없다. **앞 3000자 + 뒤 1000자**만 쓴다. 뒷부분도 넣는 이유는 회의 마무리에 성격이 드러나는 경우가 많아서다. 그리고 잘랐다는 사실을 프롬프트에 명시해 모델이 "중간이 비었다"고 오해하지 않게 한다.

### 5.5 RPA 과제 분리 (`report_generation.py:56`)

한 인터뷰에 업무 설명이 여러 개 섞여 있는 상황을 처리한다.

```python
task_batch = runner.run(create_rpa_segmenter_agent(model),
                        rpa_task_segmentation_input(state["transcript"], max_tasks),
                        RpaTaskBatch)

ordered_tasks = sorted(task_batch.tasks, key=lambda item: item.order)
total_tasks = len(ordered_tasks)
selected_tasks = ordered_tasks[:max_tasks]          # ← 초과분은 잘라냄
normalized_tasks = [
    task.model_copy(update={"task_id": f"T{index:02d}", "order": index})
    for index, task in enumerate(selected_tasks, start=1)
]
```

**ID를 코드가 다시 매긴다.** LLM이 `task_id`를 뭐라고 주든 무시하고 `T01`, `T02`로 덮어쓴다. 뒤에 나올 답변 라운드트립이 이 형식에 의존하기 때문에, LLM의 변덕에 맡길 수 없다.

**초과 처리**: 한도를 넘겨도 예외를 던지지 않는다. 앞선 N개만 분석하고 경고를 남긴다.

```python
if total_tasks > max_tasks:
    result["warnings"] = [..., f"감지된 RPA 과제 {total_tasks}개 중 ... 앞선 {max_tasks}개만 분석합니다."]
```

세그멘테이션 비용은 이미 지불했으므로, 전부 버리는 것보다 부분 결과를 주는 게 낫다는 판단이다.

### 5.6 보고서 생성 (`report_generation.py:92`)

```python
def generate_report(state, runner, model) -> dict:
    report_model = _report_model(state)
    is_rpa = report_model is RpaBusinessAnalysisReport
    if is_rpa:
        task_batch = state.get("rpa_task_batch")
        reports = [
            _parse_report(runner, model,
                          rpa_task_analysis_input(segment, task_batch.shared_context),
                          RpaBusinessAnalysisReport)
            for segment in task_batch.tasks          # ← 과제마다 1회 호출
        ]
        report = RpaBusinessAnalysisBatch(...)
    else:
        report = _parse_report(runner, model, report_input(...), report_model)
```

**과제마다 별도 LLM 호출**을 한다. 한 번에 전부 시키지 않는 이유:

- 프롬프트에 **해당 과제의 원문 구간(`segment.source_text`)만** 넣으므로 다른 과제 내용이 섞이지 않는다.
- 출력이 짧아 스키마 준수율이 높다.
- 과제 하나가 이상해도 나머지는 멀쩡하다.

대가는 비용이다. 과제 N개 = 호출 N회.

`_report_model`(`report_generation.py:29`)의 미묘한 동작을 짚어둔다.

```python
if isinstance(state.get("report"), RpaBusinessAnalysisBatch):
    return RpaBusinessAnalysisBatch        # ← 이미 batch가 있으면 batch
if state.get("report_template") == ReportTemplate.RPA_BUSINESS_ANALYSIS:
    return RpaBusinessAnalysisReport       # ← 최초 생성 시
return MeetingReport
```

- **최초 생성 시**: `state["report"]`가 아직 없음 → `RpaBusinessAnalysisReport` 반환 → `is_rpa=True` → 과제별 루프 → 결과는 Batch
- **재수정 시**: `state["report"]`가 Batch임 → `RpaBusinessAnalysisBatch` 반환 → Reviser가 **batch 전체를 한 번에** 다시 씀

같은 함수가 호출 시점에 따라 다른 답을 준다. 읽을 때 헷갈리기 쉬운 지점이다.

### 5.7 보고서 검증 (`workflows/report_validation.py`) — LLM 없음

**순수한 규칙 검사**다. 두 가지를 동시에 한다.

```python
updates: dict[str, object] = {}
for field_name, label in LIST_FIELDS.items():
    values = getattr(report, field_name)
    cleaned = [value.strip() for value in values]       # ① 정규화
    if any(not value for value in cleaned):
        errors.append(f"{label}에 빈 항목이 있습니다.")  # ② 오류 수집
    updates[field_name] = cleaned

normalized_report = report.model_copy(update=updates)
return {"report": normalized_report, "validation_errors": errors, ...}
```

**공백 정리 같은 건 그냥 고쳐버리고**(①), 진짜 문제만 오류로 올린다(②). LLM에게 "앞뒤 공백을 지워주세요"라고 다시 시키는 건 낭비다.

교차 검증도 있다 (`report_validation.py:80`).

```python
classification = state.get("classification")
if classification and report.meeting_type != classification.meeting_type:
    errors.append("분류 결과와 회의록의 회의 유형이 다릅니다.")
```

Classifier는 "의사결정 회의"라 했는데 Writer가 "브레인스토밍"으로 썼다면 오류다. **서로 다른 두 Agent의 출력을 코드가 대조**한다. 단일 Agent로는 잡을 수 없는 종류의 검증이다.

batch일 땐 원소마다 검증하고 오류 앞에 과제 표식을 붙인다.

```python
errors.extend(f"[{segment.task_id} {segment.task_name}] {error}" for error in task_errors)
```

Reviser가 "어느 과제의 문제인지" 알아야 고칠 수 있기 때문이다.

---

## 6. 가장 복잡한 곳: RPA 검토 (`workflows/rpa_review.py`, 469줄)

### 6.1 하이브리드 검토 — 규칙과 LLM을 겹쳐 쓴다

```python
deterministic = detect_rpa_gaps(report)              # ① 규칙 기반
try:
    review = runner.run(create_rpa_reviewer_agent(model), ..., RpaReviewDecision)
except Exception:
    review = _fallback_review(deterministic)          # ② LLM 죽으면 규칙만으로
    warnings.append("RPA Reviewer Agent의 의미 검토를 완료하지 못해 ...")

questions = _merge_questions(deterministic, review.questions)   # ③ 합치기
rule_score = _rule_score(questions)

if questions:
    action = RpaReviewAction.ASK_USER                 # ④ 질문 있으면 무조건 물어봄
elif review.action == RpaReviewAction.REVISE and review.contradictions:
    action = RpaReviewAction.REVISE
else:
    action = RpaReviewAction.APPROVE

normalized_review = review.model_copy(update={
    "action": action,
    "completeness_score": min(review.completeness_score, rule_score),   # ⑤ ★
    "questions": questions,
})
```

**⑤번이 이 프로젝트에서 가장 잘 설계된 한 줄이다.**

LLM에게 "네 결과물의 완성도를 점수로 매겨봐"라고 하면 대체로 후하게 준다. 여기서는 규칙 기반 점수를 **상한**으로 씌운다. 필수 항목이 3개 비었으면 규칙 점수는 40점이고, LLM이 95점을 불러도 최종은 40점이다. **LLM은 점수를 낮출 수만 있고 높일 수는 없다.**

`_rule_score`(`rpa_review.py:165`)는 단순하다.

```python
return max(0, 100 - blocking * 20 - important * 8)
```

**④번**도 중요하다. LLM이 `APPROVE`라고 해도 **규칙이 잡은 질문이 하나라도 남아 있으면 `ASK_USER`로 강등된다.** LLM에게 최종 승인권이 없다.

**②번** — Reviewer 호출이 실패해도 규칙 기반 검토로 대체하고 계속 간다. LLM 하나 죽었다고 파이프라인 전체가 죽지 않는다.

### 6.2 `detect_rpa_gaps` — 도메인 지식이 코드로 박힌 곳 (`rpa_review.py:56`)

```python
if not report.process_steps:
    gaps.append(_question(
        "process_steps",
        "실제 업무를 시작부터 완료까지 순서대로 설명해 주세요.",
        "업무 단계가 없으면 자동화 대상 동작을 설계할 수 없습니다.",
        QuestionPriority.BLOCKING,
        "1) ERP 로그인 2) 전일 자료 조회 3) 엑셀 다운로드 4) 결과 메일 발송",
    ))
```

8개 규칙이 있고, 각각 **RPA 컨설턴트가 실제로 확인하는 항목**이다.

| 우선순위 | 항목 | 없으면 |
|---|---|---|
| BLOCKING | 업무 단계 | 자동화 동작 설계 불가 |
| BLOCKING | 자동화 범위 | 완료 기준 정의 불가 |
| BLOCKING | 사람 판단/예외 | **잘못된 자동 처리 위험** |
| IMPORTANT | 사용 시스템 | 기술 선택 불가 |
| IMPORTANT | 입출력 데이터 | 인터페이스 설계 불가 |
| IMPORTANT | 보안·권한 | 운영 방식 미정 |
| IMPORTANT | 업무량 | 기대효과 산정 불가 |
| IMPORTANT | 업무 책임자 | 예외 대응 주체 불명 |

각 질문에 `example_answer`가 붙어 있는 게 좋은 UX다. 현업 담당자는 "자동화 범위가 뭐냐"고 물으면 막막하지만, "자료 다운로드부터 정상 건 대사까지" 같은 예시를 보면 바로 답한다.

세 번째 BLOCKING 항목이 특히 중요하다. **사람이 판단해야 할 단계를 놓치면 RPA가 잘못된 처리를 자동으로 반복한다.** 금액 불일치 건을 로봇이 멋대로 승인하는 것 같은 사고다.

`_is_unknown`(`rpa_review.py:36`)이 "미정", "모름", "확인 필요" 등을 **값이 없는 것과 동일하게** 취급한다. LLM이 성실하게 "미정"이라고 쓴 걸 "채워졌다"고 오해하지 않기 위해서다.

### 6.3 batch 검토 — 재귀 구조 (`rpa_review.py:232`)

`review_rpa_completeness`는 **자기 자신을 부른다.**

```python
def review_rpa_completeness(state, runner, model) -> dict:
    report = state["report"]
    if isinstance(report, RpaBusinessAnalysisBatch):
        for segment, task_report in zip(report.task_segments, report.reports, strict=True):
            task_result = review_rpa_completeness(          # ← 재귀
                {
                    "report": task_report,                 # 과제 1건
                    "transcript": segment.source_text,     # 그 과제의 원문만
                    "warnings": [],
                    "clarification_round": ...,
                },
                runner, model,
            )
            ...
        # 결과 취합
        return {...}

    # 여기부터는 단일 보고서 처리 (6.1절 내용)
```

- **위쪽 분기** = 여러 과제를 하나씩 풀어 아래쪽에 넘기고, 결과를 모으는 조립 담당
- **아래쪽** = 과제 1건을 실제로 검토하는 담당

재귀 호출 시 **가짜 state**를 만들어 넘기는 게 영리하다. `transcript` 자리에 `segment.source_text`(그 과제의 원문 구간)만 넣는다. 그래서 아래쪽 코드는 "이게 batch의 일부"라는 걸 전혀 모른 채 평소처럼 동작한다.

`strict=True`가 붙은 `zip`은 두 리스트 길이가 다르면 예외를 낸다. 과제와 분석서가 어긋나면 조용히 잘려나가는 대신 즉시 터진다.

### 6.4 질문에 과제 꼬리표 붙이기

```python
tagged_questions = [
    question.model_copy(update={
        "task_id": segment.task_id,                        # "T01"
        "field": f"{segment.task_id}.{question.field}",    # "T01.systems"
    })
    for question in task_review.questions[:3]
]
```

**`field`에 과제 ID를 접두사로 붙인다.** 과제 3개가 전부 "사용 시스템"을 물으면 `field`가 전부 `"systems"`라 답변을 구분할 수 없다. `"T01.systems"`, `"T02.systems"`로 만들어 충돌을 없앤다. 이 접두사가 6.6절의 라운드트립에서 되돌려진다.

### 6.5 `_limit_batch_questions` — 5개만, 공평하게 (`rpa_review.py:171`)

리뷰 지적을 반영한 부분이다. 과제 10개면 최대 30문항이 뜨던 문제를 해결한다.

**2단계 선발**을 한다.

```python
# 1단계: 각 과제의 1순위 질문을 하나씩
first_per_task = sorted(
    (group[0] for group in groups),
    key=lambda item: (PRIORITY_ORDER[item.priority], item.task_id or "", item.field),
)
selected.extend(first_per_task[:MAX_QUESTIONS_PER_ROUND])

# 2단계: 자리가 남으면 나머지를 우선순위 순으로
if len(selected) < MAX_QUESTIONS_PER_ROUND:
    selected_fields = {(item.task_id, item.field) for item in selected}
    remaining = sorted((item for group in groups for item in group
                        if (item.task_id, item.field) not in selected_fields), key=...)
    selected.extend(remaining[: MAX_QUESTIONS_PER_ROUND - len(selected)])

return selected, total - len(selected)
```

**왜 2단계인가**: 그냥 우선순위 순으로 5개를 자르면, T01이 BLOCKING 5개를 가진 경우 **T01 질문만 5개** 뽑히고 나머지 과제는 한 마디도 못 묻는다. 1단계에서 과제마다 한 자리씩 확보하면 그런 편중이 안 생긴다.

버려지지 않고 **다음 라운드로 미뤄진다**는 걸 사용자에게 알린다.

```python
deferred_warning = (
    f"추가 확인 질문 {deferred_count}개는 한 번에 최대 "
    f"{MAX_QUESTIONS_PER_ROUND}개만 표시하는 정책에 따라 다음 검토 라운드로 미뤘습니다."
)
```

`(task_id, field)` **튜플**로 중복을 판정하는 것도 정확한 선택이다. `field`만 보면 다른 과제의 같은 항목이 중복으로 걸러진다.

### 6.6 답변 반영 — 라운드트립의 완성 (`rpa_review.py:360`)

`field` 접두사가 어떻게 왕복하는지가 이 파일의 마지막 퍼즐이다.

```
① 검토      T01 과제의 "systems" 질문 생성
              → field = "T01.systems"          [접두사 붙임]
                            ↓
② 화면      answers["T01.systems"] = "SAP, Outlook"     (app.py:238)
                            ↓
③ 서비스    clarification_answers = {"T01.systems": "SAP, Outlook"}
                            ↓
④ 반영      prefix = "T01."
            task_answers = {"systems": "SAP, Outlook"}  [접두사 뗌]
                            ↓
⑤ Enricher  T01 분석서만 갱신
```

④번 코드:

```python
prefix = f"{segment.task_id}."
task_answers = {
    field.removeprefix(prefix): answer
    for field, answer in all_answers.items()
    if field.startswith(prefix)              # ← 이 과제 답변만 골라냄
}
```

그리고 이 함수도 **재귀**다. batch면 과제별로 쪼개서 자기 자신을 부르고, 단일이면 실제로 Enricher Agent를 호출한다.

절약 장치가 하나 있다.

```python
if not answers:
    return {"current_step": "rpa_answers_applied"}     # LLM 호출 없음
```

답변이 없는 과제는 **LLM을 부르지 않는다.** 과제 10개 중 2개만 답했다면 Enricher 호출은 2회다.

Enricher 프롬프트(`prompts.py`)에도 방어가 걸려 있다.

> '모름', '미정', '확인 필요' 답변은 사실로 꾸며 채우지 말고 해당 항목을 미정 또는 추가 확인사항으로 유지하세요.
> 답변과 기존 내용이 충돌하면 단정하지 말고 open_questions에 충돌 내용을 남기세요.

사용자가 "모르겠어요"라고 답했는데 LLM이 그럴듯한 값을 지어내는 걸 막고, 답변이 기존 분석과 모순되면 **임의로 판정하지 않고 열린 질문으로 남긴다.**

---

## 7. Markdown 변환 (`renderer.py`) — LLM 없음

`report` 객체를 문자열로 바꾼다. **순수 함수**라서 같은 입력이면 항상 같은 출력이다.

여기서 Markdown을 LLM에게 시키지 않는 게 중요하다. 매번 형식이 달라지고, 비용이 들고, 내용이 변조될 수 있다. 형식 변환은 코드가 할 일이다.

**표 셀 이스케이프**가 눈여겨볼 부분이다.

```python
def _escape_table_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>")
```

업무 내용에 `|`가 들어 있으면 Markdown 표가 깨진다. 줄바꿈도 마찬가지라 `<br>`로 바꾼다.

**빈 목록 처리**:

```python
def _bullet_list(values: list[str]) -> str:
    cleaned = [value.strip() for value in values if value.strip()]
    if not cleaned:
        return f"- {EMPTY_VALUE}"        # "- 해당 사항 없음"
    return "\n".join(f"- {value}" for value in cleaned)
```

빈 섹션을 그냥 두면 "누락"인지 "정말 없음"인지 알 수 없다. 기본 회의록은 명시적으로 "해당 사항 없음"이라 쓴다.

RPA 업무분석서는 다르다. 빈 목록은 "없다고 확인됨"이 아니라 "인터뷰에서 언급되지 않음"이므로 `NOT_STATED`("인터뷰에서 확인되지 않음")로 쓴다. `rpa_unconfirmed_items`가 개발 착수 체크리스트의 미확인·일부 확인 항목(과 미정인 업무 담당자)을 모아 과제 맨 앞의 "확인 필요 사항"에 표시하고, `rpa_followup_count`는 그 수에 추가 확인 질문 수를 더해 과제 요약표의 "확인 필요" 열을 만든다. `rpa_readiness`는 확인됨·해당 없음 항목 수로 "개발 준비도 n/11"을 만든다.

**과제 단위 렌더링과 제목 단계** (`render_rpa_task_section`):

```python
def render_rpa_task_section(report, *, level=1, heading=None) -> str:
    top, sub = "#" * level, "#" * (level + 1)
```

과제 하나를 그리는 함수가 제목 단계를 인자로 받는다. 단일 분석서는 `level=1`, 다과제 문서는 `level=2`와 `T01 · 과제명` 제목으로 이어 붙여 최상위 제목이 하나인 문서를 만든다. 화면의 과제별 탭은 탭 이름이 제목 역할을 하므로 `heading=""`로 제목 줄을 생략한다. 문자열을 다시 파싱해 제목을 낮추던 방식보다 단순하고, 같은 함수가 문서와 화면을 함께 만든다.

다과제 문서의 맨 앞 과제 요약표는 `rpa_overview_rows`가 만든다. 화면 요약표도 같은 행을 쓰고 "근거 확인 필요" 열만 덧붙인다.

---

## 8. 서비스 경계 (`service.py`, 417줄)

### 8.1 진입점 4개

| 함수 | 용도 | LLM 호출 |
|---|---|---|
| `run_meeting_agent` | 음성 파일 | STT + 분석 전체 |
| `run_transcript_agent` | 전사문 | 분석만 (STT 없음) |
| `continue_rpa_analysis` | 답변 반영 후 재개 | Enricher + 재검토 |
| `force_publish_to_notion` | 차단 해제 후 수동 게시 | **없음** |

### 8.2 3중 예외 처리 — 밖으로 아무것도 새지 않는다

세 진입점 모두 같은 구조다.

```python
try:
    ...                                          # 본 작업
except MeetingAgentError as exc:                 # ① 예상된 실패
    logger.warning("request_id=%s known_error=%s", request_id, type(exc).__name__)
    return PipelineResult(status=FAILED, errors=[str(exc)])
except Exception:                                # ② 예상 못한 실패
    logger.exception("request_id=%s unexpected_pipeline_error", request_id)
    return PipelineResult(status=FAILED,
                          errors=[f"예상하지 못한 오류가 발생했습니다. 요청 ID: {request_id}"])
```

**①과 ②의 차이**가 설계의 핵심이다.

| | `MeetingAgentError` (예상된 실패) | `Exception` (예상 못한 실패) |
|---|---|---|
| 예 | "파일이 50MB를 넘습니다" | 라이브러리 내부 버그 |
| 사용자에게 | **원문 그대로** — 고칠 방법을 안다 | **요청 ID만** |
| 로그 | `warning` (스택 없음) | `exception` (전체 스택) |

②에서 예외 메시지를 감추는 이유: 예상 못한 예외에는 파일 경로, API 키 조각, 내부 구조가 섞여 있을 수 있다. 사용자는 요청 ID만 받고, **개발자는 로그에서 그 ID로 전체 스택을 찾는다.**

로그를 보면 `type(exc).__name__`만 기록한다. 예외 메시지에 회의 내용이 들어갈 수 있으므로 **클래스 이름만** 남긴다.

`errors.py`(29줄)의 계층이 이 분기를 가능하게 한다.

```
MeetingAgentError                 ← 이걸 잡으면 아래가 전부 잡힘
├─ ConfigurationError
├─ InputValidationError
├─ TranscriptionError
├─ ClassificationError
├─ ReportGenerationError
└─ PublishError
```

### 8.3 클라이언트 생성 — 필요할 때만

```python
def _resolve_agent_runner(settings, api_key, agent_runner) -> AgentRunner:
    if agent_runner is not None:
        return agent_runner                      # 주입됐으면 그대로 (테스트)
    return OpenAIAgentRunner(
        settings.resolve_openai_api_key(api_key),
        timeout_seconds=settings.openai_timeout_seconds,
    )
```

전사문 경로는 `_resolve_agent_runner`(Agent만), 음성 경로는 `_resolve_audio_runtimes`(Agent + STT 클라이언트)를 쓴다. **전사문 분석에는 STT 클라이언트를 아예 만들지 않는다.**

`resolve_openai_api_key`는 **키가 실제로 필요할 때만** 호출된다. 테스트에서 runner를 주입하면 키 없이도 돈다.

### 8.4 `continue_rpa_analysis` — 재개의 안전장치

```python
if previous_result.status != PipelineStatus.NEEDS_INPUT:
    raise ConfigurationError("추가 답변을 기다리는 RPA 분석만 이어서 실행할 수 있습니다.")
if previous_result.report_template != ReportTemplate.RPA_BUSINESS_ANALYSIS:
    raise ConfigurationError("RPA 업무분석 결과에만 추가 답변을 반영할 수 있습니다.")
if not isinstance(previous_result.report, (RpaBusinessAnalysisReport, RpaBusinessAnalysisBatch)):
    raise ConfigurationError("이어갈 RPA 업무분석 초안이 없습니다.")
if not previous_result.transcript or not previous_result.classification:
    raise ConfigurationError("이어갈 분석의 전사문 또는 분류 결과가 없습니다.")
```

**4중 사전 검사.** Streamlit은 상태 관리가 느슨해서 오래된 결과로 재개가 눌릴 수 있다. 여기서 전부 막는다.

라운드 계산에 트릭이 하나 있다.

```python
next_round = previous_result.clarification_round + 1
if proceed_with_unknowns:
    next_round = app_settings.max_clarification_rounds   # ← 한도로 점프
```

「미정으로 계속」을 누르면 라운드를 **한도값으로 점프**시킨다. 그러면 `_analyze_report`의 `clarification_round < max_clarification_rounds` 조건이 자동으로 거짓이 되어, 다시 묻지 않고 경고 처리로 넘어간다. **분기 조건을 추가하지 않고 기존 조건을 재활용**한 깔끔한 방법이다.

### 8.5 `force_publish_to_notion` — 사람이 책임지는 우회로

자동 게시가 차단됐지만 사용자가 "알고 있으니 그냥 올려"라고 할 때 쓴다.

```python
if not previous_result.notion_publish_blocked:
    raise ConfigurationError("자동 게시가 차단된 결과만 수동으로 게시할 수 있습니다.")
if previous_result.notion_page_url:
    raise ConfigurationError("이미 Notion에 게시된 결과입니다.")    # 중복 게시 방지
...
url = publish_report(previous_result.report_markdown, settings, client=notion_client)
warnings.append("사용자가 미확인 필수 항목 경고를 확인하고 Notion 게시 차단을 수동으로 해제했습니다.")
return previous_result.model_copy(update={
    "status": PipelineStatus.COMPLETED_WITH_WARNING,     # ← COMPLETED 아님
    "notion_publish_overridden": True,                    # ← 기록으로 남김
    ...
})
```

세 가지가 눈여겨볼 점이다.

1. **LLM을 부르지 않는다.** 이미 만들어진 Markdown을 그대로 올린다.
2. **상태를 `COMPLETED`로 올리지 않는다.** 미확인 항목이 남아 있다는 사실은 변하지 않는다.
3. **`notion_publish_overridden=True`로 흔적을 남긴다.** 나중에 "이 문서는 왜 미완성인데 올라갔지?"를 추적할 수 있다.

화면(`app.py:529`)에서도 **체크박스로 명시적 동의**를 받은 뒤에야 버튼이 활성화된다.

---

## 9. Notion 연동 (`integrations/notion.py`, 64줄)

```python
def publish_report(markdown: str, settings: Settings, client: Any | None = None) -> str:
    if not settings.notion_available:
        raise PublishError("Notion 게시 설정이 완료되지 않았습니다.")
    try:
        client = _client_for(settings, client)
        url = _create_page(markdown, settings, client)
    except PublishError:
        raise                                    # ① 내 예외는 그대로
    except Exception as exc:
        raise PublishError("Notion 게시에 실패했습니다. ...") from exc   # ② 나머지는 감쌈
    return url
```

**①과 ②의 순서가 중요하다.** `PublishError`를 먼저 잡아 그대로 올려보내지 않으면, 아래 `except Exception`이 자기 예외를 다시 감싸서 메시지가 뭉개진다.

`from exc`를 붙이면 원래 예외가 `__cause__`로 보존되어 로그에서 진짜 원인을 볼 수 있다. 사용자에겐 안전한 메시지, 로그엔 전체 정보 — 8.2절과 같은 원칙이다.

`_client_for`에서 `notion_client` import가 **함수 안에** 있다.

```python
def _client_for(settings, client=None):
    if client is not None:
        return client
    from notion_client import Client       # ← 여기서 import
```

Notion을 안 쓰면 라이브러리를 아예 로드하지 않는다. 앱 시작이 조금 빨라지고, 테스트에서 mock을 넣으면 실제 라이브러리를 건드리지 않는다.

> `NOTION_API_VERSION = "2026-03-11"`과 `pages.create(markdown=...)` 조합은 mock 테스트로는 검증되지 않는다 (`notion-client`의 `create`가 `**kwargs` 패스스루라 무엇을 보내도 통과한다). 실제 토큰으로 1회 게시해 확인이 필요한 부분이다.

---

## 10. 화면 (`app.py`, 592줄)

Streamlit은 **사용자가 뭔가 할 때마다 스크립트 전체를 처음부터 다시 실행한다.** 이걸 모르면 코드가 이상해 보인다.

### 10.1 상태 유지

```python
def _init_session() -> None:
    st.session_state.setdefault("pipeline_result", None)
```

`st.session_state`만 재실행을 넘어 살아남는다. 일반 변수는 매번 초기화된다.

### 10.2 진행 표시

```python
status_box = st.status("분석을 시작합니다...", expanded=True)

def progress(step: str) -> None:
    status_box.write(f"✓ {STEP_LABELS.get(step, step)}")

result = run_meeting_agent(..., progress_callback=progress, ...)
```

**클로저**를 콜백으로 넘긴다. 워크플로가 `_apply`에서 `current_step`을 바꿀 때마다 이 함수가 불려 화면에 한 줄씩 찍힌다. **워크플로는 Streamlit의 존재를 모른다** — 그냥 `Callable[[str], None]`을 받을 뿐이다.

`STEP_LABELS.get(step, step)`으로 매핑에 없는 단계도 원문으로 표시한다.

### 10.3 업로드 파일 정리

```python
finally:
    if temp_path and temp_path.exists():
        try:
            temp_path.unlink()
        except OSError:
            logging.getLogger(__name__).warning("temporary_upload_cleanup_failed")
```

`finally`라서 성공·실패 무관하게 지운다. 삭제 실패도 잡아서 그것 때문에 앱이 죽지 않게 한다.

### 10.4 계측 표시 (`app.py:193`)

```python
if result.agent_metrics:
    total_duration = sum(metric.duration_ms for metric in result.agent_metrics)
    total_tokens = sum(metric.total_tokens for metric in result.agent_metrics)
    st.caption(f"Agent 호출 {len(result.agent_metrics)}회 · "
               f"누적 {total_duration / 1000:.1f}초 · 총 토큰 {total_tokens:,}")
```

"실행 정보" 탭에서 호출 횟수·누적 시간·총 토큰을 보여준다. **PoC의 판정 근거**가 되는 숫자다.

### 10.5 질문 폼

```python
with st.form(f"rpa-clarification-{result.request_id}-{result.clarification_round}"):
    for index, question in enumerate(review.questions, start=1):
        ...
        answers[question.field] = st.text_area(...)      # ← field가 key
```

`st.form`으로 감싸면 **제출 버튼을 누를 때까지 재실행이 안 일어난다.** 폼이 없으면 글자 하나 칠 때마다 전체가 다시 돌아 입력이 사라진다.

폼 key에 `request_id`와 `clarification_round`를 넣어, 라운드가 바뀌면 **새 폼으로 인식되어 입력칸이 비워진다.**

`answers`의 키가 `question.field`(`"T01.systems"`)라는 게 6.6절 라운드트립의 시작점이다.

---

## 11. 테스트 구조 (66개)

### 11.1 `FakeOpenAI` — 가짜 하나로 두 역할 (`tests/conftest.py:46`)

```python
class FakeOpenAI:
    def __init__(self, transcript: str, responses: list[object]):
        self.responses = FakeResponses(responses)
        self.audio = SimpleNamespace(transcriptions=FakeTranscriptions(transcript))

    def run(self, agent, prompt: str, output_type):
        """Implement the same narrow contract as the production AgentRunner."""
        response = self.responses.parse(agent_name=agent.name, model=agent.model,
                                        prompt=prompt, output_type=output_type)
        value = response.output_parsed
        if isinstance(value, output_type):
            return value
        return output_type.model_validate(value)
```

- `.run()` → `AgentRunner` 역할
- `.audio.transcriptions.create()` → STT 클라이언트 역할

3절의 `Protocol`이 있었기에 가능하다. 상속 없이 **모양만 맞추면** 통과한다.

### 11.2 미리 정해둔 응답을 순서대로

```python
client = FakeOpenAI(TRANSCRIPT, [classification, rpa_task_batch, rpa_report, approved_review])
```

`FakeResponses.parse`가 리스트에서 하나씩 `pop(0)`한다. 즉 **테스트가 LLM 호출 순서를 검증한다.** 순서가 바뀌면 타입이 안 맞아 터진다.

리스트가 비면 `AssertionError("예상하지 않은 Responses API 호출입니다.")` — **예상보다 많이 호출해도 잡힌다.**

목록에 예외를 넣으면 실패 시나리오도 만든다.

```python
if isinstance(value, Exception):
    raise value
```

### 11.3 무엇을 검증하나

```python
def test_invalid_transcript_stops_before_llm(tmp_path) -> None:
    client = FakeOpenAI("너무 짧음", [])
    result = _run(Settings(min_transcript_length=30), client, _initial_state(str(audio)))
    assert result["status"] == PipelineStatus.FAILED
    assert client.responses.calls == []          # ← LLM 호출 0회
```

결과뿐 아니라 **"호출하지 않았음"**까지 확인한다. 비용 절감 로직의 회귀를 잡는 방법이다.

```python
assert client.responses.calls[1]["output_type"] is RpaTaskBatch
assert client.responses.calls[2]["output_type"] is RpaBusinessAnalysisReport
```

**어떤 Agent가 몇 번째로 불렸는지**까지 확인한다.

---

## 12. 전체 흐름 추적

### 12.1 기본 회의록 (전사문 붙여넣기)

```
사용자가 「분석 시작」 클릭
  ↓
app.py: run_transcript_agent(전사문, ...)
  ↓
service.py: request_id 발급, Settings 로드, OpenAIAgentRunner 생성
            initial_state 구성 (status=RUNNING)
  ↓
MeetingWorkflow.run()
  │ input_mode=TRANSCRIPT → 음성 블록 건너뜀
  ├─ _validate_transcript()      길이·반복 확인          [LLM 0회]
  ├─ classify_meeting()          Classifier Agent        [LLM 1회] ✓ 분류 완료
  ├─ (RPA 아님 → 세그멘테이션 건너뜀)
  ├─ generate_report()           Writer Agent            [LLM 1회] ✓ 생성 완료
  └─ _analyze_report()
       ├─ validate_report()      규칙 검증               [LLM 0회] ✓ 검증 완료
       │    └─ 유형 불일치 발견 → revise_report()        [LLM 1회] ✓ 수정 완료
       │       (retry_count 0 → 1) → 루프 재진입
       ├─ validate_report()      → 통과                  [LLM 0회]
       ├─ _render()              Markdown 변환           [LLM 0회] ✓ Markdown 완료
       └─ _publish_or_finish()   → COMPLETED                       ✓ 분석 완료
  ↓
service.py: _attach_agent_metrics() → _result_from_state()
  ↓
app.py: 탭 3개로 표시 + Markdown 다운로드 버튼
```

**LLM 총 3회** (분류 1 + 생성 1 + 수정 1)

### 12.2 RPA 업무분석 (과제 2개, 질문 발생)

```
[1회차 실행]
  ├─ classify_meeting()                            [LLM 1회]
  ├─ segment_rpa_tasks()      과제 2개 분리        [LLM 1회]
  │    → T01, T02로 ID 재부여
  ├─ generate_report()        과제별 분석          [LLM 2회]
  │    → RpaBusinessAnalysisBatch(reports=[2건])
  └─ _analyze_report()
       ├─ validate_report()   과제별 검증, 통과    [LLM 0회]
       └─ review_rpa_completeness()  (batch → 재귀)
            ├─ T01: detect_rpa_gaps + Reviewer     [LLM 1회]
            │        → field에 "T01." 접두사
            ├─ T02: detect_rpa_gaps + Reviewer     [LLM 1회]
            │        → field에 "T02." 접두사
            └─ _limit_batch_questions()
                 → 과제별 1개씩 + 우선순위로 5개까지
                 → 미표시분은 경고로 안내
       → action=ASK_USER, clarification_round(0) < 2
       → pause_for_clarification()
            status = NEEDS_INPUT
            notion_publish_blocked = True     ★ 게시 차단
                                    [1회차 LLM 6회]
  ↓
app.py: 질문 폼 표시 (answers["T01.systems"] = "SAP, Outlook")
사용자가 「답변 반영 후 재검토」 클릭
  ↓
[2회차 실행 — continue_rpa_analysis]
  ├─ 4중 사전 검사 통과
  ├─ next_round = 0 + 1 = 1
  ├─ 이전 report / transcript / classification 이어받음
  │    ★ 전사·분류·분리·생성 전부 건너뜀
  └─ MeetingWorkflow.run() → resume_rpa_review=True
       ├─ enrich_rpa_report()  (batch → 재귀)
       │    ├─ T01: "T01." 떼어내고 답변 반영      [LLM 1회]
       │    └─ T02: 답변 없음 → 건너뜀             [LLM 0회]
       └─ _analyze_report()
            ├─ validate_report()                   [LLM 0회]
            └─ review_rpa_completeness()  재검토   [LLM 2회]
                 → 이번엔 APPROVE
            ├─ _render()
            └─ _publish_or_finish() → COMPLETED
                                    [2회차 LLM 3회]
```

**LLM 총 9회.** 재개 시 전사·분류·분리·생성을 건너뛴 덕에 아꼈다.

**과제 N개일 때 1회차 호출 수 = 2N + 2** (분류 1 + 분리 1 + 분석 N + 검토 N)

---

## 13. 이 코드에서 배울 만한 설계 6가지

| # | 패턴 | 어디서 | 왜 |
|---|---|---|---|
| 1 | **판단은 LLM, 통제는 코드** | `_analyze_report`의 재시도 한도 | 무한 루프·비용 폭주가 구조적으로 불가능 |
| 2 | **LLM 출력에 상한 씌우기** | `min(review.completeness_score, rule_score)` | 자기평가 부풀리기 차단 |
| 3 | **Protocol로 경계 좁히기** | `AgentRunner` | 테스트 66개가 API 없이, 0원으로 실행 |
| 4 | **상태 변경 지점 단일화** | `_apply` | 진행 보고가 공짜, 각 단계 단독 테스트 가능 |
| 5 | **실패 등급 나누기** | `MeetingAgentError` vs `Exception` | 사용자에겐 안전한 메시지, 로그엔 전체 정보 |
| 6 | **부가 기능 격리** | Notion 실패 → 경고만 | 게시가 죽어도 분석 결과는 살아남음 |

---

## 부록 A. 파일 지도

| 파일 | 줄 | 한 줄 요약 |
|---|---:|---|
| `app.py` | 592 | Streamlit 화면. 로직 없음 |
| `service.py` | 417 | 진입점 4개 + 예외 방벽 |
| `workflows/meeting.py` | 270 | **상태 기계. 여기부터 읽어라** |
| `workflows/rpa_review.py` | 469 | 규칙+LLM 하이브리드 검토, 재귀 구조 |
| `workflows/report_generation.py` | 150 | 과제 분리 / 생성 / 자동 수정 |
| `workflows/report_validation.py` | 168 | 규칙 검증 + 정규화 (LLM 없음) |
| `workflows/classification.py` | 51 | 유형 분류 + 2회 재시도 + 폴백 |
| `workflows/transcript_validation.py` | 45 | 길이 + 반복 탐지 |
| `workflows/input_validation.py` | 36 | 음성 파일 사전 검사 |
| `schemas.py` | 389 | **모든 데이터 모양. 여기도 먼저 읽어라** |
| `renderer.py` | 274 | 객체 → Markdown (순수 함수) |
| `prompts.py` | 207 | 프롬프트 문구 전부 |
| `config.py` | 138 | 설정 + Notion URL 파싱 |
| `agents/runtime.py` | 89 | **LLM 호출의 유일한 문** |
| `agents/reporters.py` | 81 | Agent 정의 6종 |
| `agents/classifier.py` | 19 | Agent 정의 1종 |
| `audio_chunking.py` | 81 | FFmpeg 25MB 분할 |
| `integrations/notion.py` | 64 | Notion 게시 (선택) |
| `tools/transcription.py` | 49 | STT 호출 |
| `transcript_input.py` | 40 | 전사문 파일 디코딩 |
| `errors.py` | 29 | 예외 계층 |

## 부록 B. 설정값

| 환경변수 | 기본 | 의미 |
|---|---|---|
| `OPENAI_API_KEY` | — | 화면 입력으로 대체 가능 |
| `OPENAI_CHAT_MODEL` | `gpt-5.6-terra` | 분석 모델 |
| `OPENAI_TRANSCRIBE_MODEL` | `gpt-transcribe` | 전사 모델 |
| `OPENAI_TIMEOUT_SECONDS` | 120 | 호출 타임아웃 (10~600) |
| `MAX_REPORT_RETRIES` | 1 | 자동 수정 횟수 (0~3) |
| `MAX_CLARIFICATION_ROUNDS` | 2 | 질문 라운드 (1~3) |
| `MAX_RPA_TASKS` | 10 | 한 번에 분석할 과제 (1~30) |
| `MIN_TRANSCRIPT_LENGTH` | 30 | 최소 전사문 길이 |
| `ENABLE_NOTION_PUBLISH` | false | Notion 사용 여부 |

코드 내 상수:

| 상수 | 값 | 위치 |
|---|---|---|
| `MAX_FILE_BYTES` | 50MB | `input_validation.py:12` |
| `TRANSCRIPTION_API_MAX_BYTES` | 25MB | `audio_chunking.py:15` |
| `CHUNK_DURATION_SECONDS` | 20분 | `audio_chunking.py:16` |
| `MAX_QUESTIONS_PER_ROUND` | 5 | `rpa_review.py:27` |
| `CLASSIFICATION_MAX_CHARS` | 4,000 | `prompts.py:74` |
| `MAX_TRANSCRIPT_FILE_SIZE` | 2MB | `transcript_input.py:11` |
