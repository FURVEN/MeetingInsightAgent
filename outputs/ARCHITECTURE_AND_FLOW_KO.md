# Meeting Insight Agent 구조도·흐름도

## 1. 문서 범위

이 문서는 현재 PoC 코드의 실제 모듈 경계와 실행 흐름을 설명한다. 기능 변경 시
`outputs/CODEX_DEVELOPMENT_SPEC_KO.md`, 이 문서, 회귀 테스트를 같은 변경에서 함께
갱신한다.

핵심 설계는 다음과 같다.

- OpenAI Agents SDK는 역할별 전문 Agent의 구조화 출력 실행에 사용한다.
- 단계 순서, 분기, 재시도, Human-in-the-loop, 게시 차단은 Python 코드가 통제한다.
- 외부 시스템은 `AgentRunner`, STT Tool, Notion Integration 경계 뒤에 둔다.
- UI는 SDK 객체를 직접 다루지 않고 `PipelineResult`만 사용한다.

## 2. 전체 시스템 구조도

```mermaid
flowchart LR
    U["사용자"] --> UI["Streamlit UI<br/>app.py"]

    subgraph APP["Meeting Insight Agent"]
        UI --> SVC["Service Boundary<br/>service.py"]
        SVC --> WF["Code Orchestrator<br/>MeetingWorkflow"]

        WF --> STEPS["Workflow Steps<br/>검증·분류·생성·검토"]
        STEPS --> AR["AgentRunner<br/>Agents SDK Runner"]
        STEPS --> STT["Transcription Tool"]
        STEPS --> RENDER["Markdown Renderer"]
        WF --> NOTION["Notion Integration"]

        CFG["Settings"] --> SVC
        CFG --> WF
        SCHEMA["Pydantic Schemas<br/>WorkflowState·PipelineResult"] --> SVC
        SCHEMA --> WF
        SCHEMA --> STEPS
    end

    AR --> OAI["OpenAI Responses API"]
    STT --> AUDIO["OpenAI Transcriptions API"]
    NOTION --> NAPI["Notion API"]
    RENDER --> UI
    NAPI --> UI
```

## 3. 모듈 의존 구조

```mermaid
flowchart TD
    APP["app.py<br/>입력·진행상태·결과·수동 게시"] --> SERVICE["service.py<br/>공개 함수·런타임 생성·안전한 오류 변환"]
    SERVICE --> ORCH["workflows/meeting.py<br/>전체 orchestration"]
    SERVICE --> RUNTIME["agents/runtime.py<br/>AgentRunner 계약·SDK 실행·사용량 계측"]
    SERVICE --> CONFIG["config.py<br/>환경·세션 설정"]

    ORCH --> CLASSIFY["workflows/classification.py"]
    ORCH --> GENERATE["workflows/report_generation.py"]
    ORCH --> VALIDATE["workflows/report_validation.py"]
    ORCH --> REVIEW["workflows/rpa_review.py"]
    ORCH --> INPUT["input/transcript validation"]
    ORCH --> TRANSCRIBE["tools/transcription.py"]
    ORCH --> RENDERER["renderer.py"]
    ORCH --> NOTION["integrations/notion.py"]

    CLASSIFY --> AGENTS["agents/<br/>역할별 Agent 정의"]
    GENERATE --> AGENTS
    REVIEW --> AGENTS
    AGENTS --> RUNTIME

    TRANSCRIBE --> CHUNK["audio_chunking.py<br/>25MB 초과 FFmpeg 분할"]
    ALL["모든 계층"] --> SCHEMAS["schemas.py<br/>도메인·상태·결과 모델"]
```

의존 방향은 아래 규칙을 따른다.

1. UI는 Service만 호출한다.
2. Workflow step은 UI를 import하지 않는다.
3. Agent 정의는 Workflow 순서와 Notion 게시 정책을 알지 못한다.
4. `agents/runtime.py`만 `Runner.run_sync`를 호출한다.
5. Notion 실패는 분석 결과 생성과 분리한다.

## 4. 전문 Agent와 코드 책임

| 구성요소 | 의미 판단 | 코드가 보장하는 정책 | 출력 |
|---|---|---|---|
| Meeting Classifier | 회의 주목적 분류 | 최대 2회 파싱, 실패 시 `other` fallback | `MeetingClassification` |
| Meeting Report Writer | 기본 회의록 작성 | 결정적 검증과 제한된 수정 | `MeetingReport` |
| RPA Task Segmenter | 전사문의 과제 경계 식별 | 등장 순서 재정렬, `T01..Tnn`, 과제 수 상한 | `RpaTaskBatch` |
| RPA Business Analyst | 과제 하나의 AS-IS 분석 | 과제별 독립 호출, 전사문 밖 추측 금지 | `RpaBusinessAnalysisReport` |
| RPA Completeness Reviewer | 누락·모순·질문 판단 | 결정적 누락 규칙 병합, 전체 질문 최대 5개 | `RpaReviewDecision` |
| RPA Answer Enricher | 사용자 답변 반영 | 기존 전사문 재사용, 라운드 상한 | 수정된 RPA 보고서 |
| Report Validation Reviser | 검증 오류 수정 | 수정 횟수 상한, 전체 재검증 | 입력 보고서와 같은 타입 |
| Material Reviewer | 현업 자료로 미확인 항목 보완 | 도구 3종, 최대 12턴, 도구 결과 대조, 분석가 승인 | `MaterialReview` |

Material Reviewer를 뺀 Agent 호출은 한 번의 구조화 출력만 요구하며 `max_turns=1`로 실행한다. Material Reviewer는 어떤 자료를 어떤 순서로 볼지 스스로 정하는 유일한 도구 사용 Agent이고, 턴마다 진행 상황을 화면에 보여준다. Agent 호출
시간과 입력·출력 토큰은 `PipelineResult.agent_metrics`에 복사한다.

## 5. 공통 입력·분석 흐름

```mermaid
flowchart TD
    START(["분석 시작"]) --> MODE{"입력 방식"}
    MODE -->|"음성"| FILE["확장자·0Byte·50MB 검증"]
    FILE --> SIZE{"25MB 초과?"}
    SIZE -->|"예"| SPLIT["FFmpeg 20분 단위 임시 분할"]
    SIZE -->|"아니오"| STT["STT"]
    SPLIT --> STT
    STT --> TRANSCRIPT["전사문"]
    MODE -->|"txt/md 또는 붙여넣기"| TRANSCRIPT

    TRANSCRIPT --> TV["길이·반복 구간 검증"]
    TV -->|"실패"| FAIL(["FAILED"])
    TV -->|"성공"| CLASSIFY["Meeting Classifier"]
    CLASSIFY --> TEMPLATE{"결과 양식"}
    TEMPLATE -->|"기본 회의록"| MEETING["기본 회의록 흐름"]
    TEMPLATE -->|"RPA 업무분석"| RPA["다과제 RPA 흐름"]
```

회의 유형 분류에는 긴 전사문의 시작 3,000자와 끝 1,000자만 사용한다. 보고서 생성과
RPA 과제 분리에는 원본 전사문 또는 과제별 원문 구간을 사용한다.

## 6. 기본 회의록 흐름

```mermaid
flowchart TD
    C["분류 완료"] --> W["Meeting Report Writer"]
    W --> V["결정적 보고서 검증"]
    V -->|"통과"| MD["Markdown 렌더링"]
    V -->|"오류 있음·재시도 가능"| REV["Report Validation Reviser"]
    REV --> V
    V -->|"재시도 소진"| WARN["경고와 함께 Markdown 생성"]
    MD --> PUB["선택적 Notion 게시 게이트"]
    WARN --> DONEW(["COMPLETED_WITH_WARNING"])
    PUB --> DONE(["COMPLETED 또는 경고 완료"])
```

## 7. 다과제 RPA와 Human-in-the-loop 흐름

```mermaid
flowchart TD
    C["분류 완료"] --> SEG["RPA Task Segmenter"]
    SEG --> LIMIT["등장 순서 정렬·T01..Tnn·MAX_RPA_TASKS 적용"]
    LIMIT --> EACH["과제별 RPA Business Analyst 순차 실행"]
    EACH --> V["과제별 결정적 검증"]

    V -->|"검증 오류·재시도 가능"| REV["Report Validation Reviser"]
    REV --> V
    V -->|"검증 통과"| REVIEW["RPA Completeness Reviewer<br/>+ 개발 착수 체크리스트 규칙"]
    V -->|"재시도 후에도 오류<br/>경고·Notion 자동 게시 차단"| REVIEW

    REVIEW --> ACTION{"검토 결과"}
    ACTION -->|"approve"| MD["통합 Markdown 렌더링"]
    ACTION -->|"revise"| BUDGET{"수정 가능?"}
    BUDGET -->|"예"| REV
    BUDGET -->|"아니오"| WARN["남은 모순을 경고로 전환"]

    ACTION -->|"ask_user"| ROUND{"확인 라운드 가능?"}
    ROUND -->|"예"| PAUSE["NEEDS_INPUT<br/>Markdown 초안·최대 5개 질문"]
    PAUSE --> ANSWER["사용자 답변 또는 미정으로 계속"]
    ANSWER --> ENRICH["RPA Answer Enricher"]
    ENRICH --> V
    ROUND -->|"아니오"| WARN

    WARN --> BLOCK["blocking/모순이 남으면<br/>Notion 자동 게시 차단"]
    BLOCK --> MD
    MD --> PUB["Notion 게시 게이트"]
```

다과제 질문은 과제별 첫 질문을 우선 후보로 배치한 뒤 우선순위 순으로 채운다. 한
라운드에 표시하지 못한 질문 수는 경고에 남기며 다음 검토에서 다시 계산한다. 체크리스트에서 나온
질문을 포함한 전체 질문은 과제별 `task_reviews`에 보관되어 '현업 확인 정리' 다운로드에 모두 들어간다.

## 8. Notion 자동·수동 게시 흐름

```mermaid
flowchart TD
    MD["Markdown 준비"] --> REQUEST{"자동 게시 요청?"}
    REQUEST -->|"아니오"| LOCAL["화면 표시·Markdown 다운로드"]
    REQUEST -->|"예"| BLOCKED{"게시 차단 상태?"}

    BLOCKED -->|"아니오"| CONFIG{"Token + 부모 Page ID 준비?"}
    CONFIG -->|"아니오"| SKIP["게시 건너뜀·경고 완료"]
    CONFIG -->|"예"| CREATE["pages.create<br/>parent + markdown"]
    CREATE -->|"성공"| URL["Notion URL 저장"]
    CREATE -->|"실패"| KEEP["Markdown 유지·게시 오류 경고"]

    BLOCKED -->|"예"| DRAFT["자동 게시 안 함<br/>초안과 차단 사유 표시"]
    DRAFT --> CONFIRM{"사용자가 경고 확인?"}
    CONFIRM -->|"아니오"| DRAFT
    CONFIRM -->|"예"| MANUAL["수동 게시 버튼"]
    MANUAL --> CONFIG2{"현재 세션 Notion 설정 준비?"}
    CONFIG2 -->|"아니오"| DRAFT
    CONFIG2 -->|"예"| CREATE2["pages.create"]
    CREATE2 -->|"성공"| AUDIT["URL 저장<br/>notion_publish_overridden=true<br/>경고 이력 보존"]
    CREATE2 -->|"실패"| DRAFT
```

수동 게시로도 `notion_publish_blocked` 원래 상태를 지우지 않는다. 차단됐던 사실과
사용자 override를 함께 남겨 결과를 해석할 수 있게 한다.

## 9. 상태와 오류 경계

```mermaid
stateDiagram-v2
    [*] --> RUNNING
    RUNNING --> FAILED: 입력·전사·분류·생성 실패
    RUNNING --> NEEDS_INPUT: RPA 추가 확인 필요
    NEEDS_INPUT --> RUNNING: 답변 반영 재개
    RUNNING --> COMPLETED: 경고 없이 완료
    RUNNING --> COMPLETED_WITH_WARNING: 검증·게시·미확인 경고
    NEEDS_INPUT --> COMPLETED_WITH_WARNING: 미정 진행 또는 수동 게시
    COMPLETED_WITH_WARNING --> COMPLETED_WITH_WARNING: Notion 수동 override
```

- 예상 가능한 애플리케이션 오류는 `MeetingAgentError` 하위 타입으로 안전한 메시지를 반환한다.
- 예기치 않은 오류는 request ID만 사용자에게 노출하고 상세 내용은 로그에 남긴다.
- Notion 오류는 전체 분석을 `FAILED`로 바꾸지 않는다.
- API 키, 토큰, 원본 SDK 응답은 `PipelineResult`에 넣지 않는다.

## 10. 데이터 생명주기

| 데이터 | 저장 위치 | 수명 |
|---|---|---|
| UI OpenAI API Key | Streamlit 세션 메모리 | 세션 또는 rerun 입력 수명 |
| UI Notion Token·부모 URL | Streamlit 세션 메모리 | 세션 수명 |
| 업로드 음성 | `work/uploads` 임시 파일 | 요청 종료 시 삭제 |
| 25MB 초과 분할 음성 | OS 임시 디렉터리 | STT context 종료 시 삭제 |
| 전사문 파일·붙여넣기 | 요청 메모리 | 실행 결과가 세션에 있는 동안 |
| 구조화 보고서·Markdown | `PipelineResult` | 현재 Streamlit 세션 |
| 실행 이력 | 저장하지 않음 | 해당 없음 |

## 11. 변경 위치 안내

| 변경 목적 | 우선 확인 파일 |
|---|---|
| 화면·입력·수동 게시 | `app.py` |
| 공개 함수·런타임·오류 경계 | `src/meeting_agent/service.py` |
| 전체 순서·재시도·게시 게이트 | `src/meeting_agent/workflows/meeting.py` |
| Agent 추가·역할 변경 | `src/meeting_agent/agents/` |
| 질문 정책·HITL | `src/meeting_agent/workflows/rpa_review.py` |
| 출력 필드 | `src/meeting_agent/schemas.py`와 `renderer.py` |
| Notion 요청 | `src/meeting_agent/integrations/notion.py` |
| 회귀 검증 | `tests/` |

## 12. 현재 의도적으로 지원하지 않는 구조

- LangGraph graph/state runtime
- Agent 간 handoff 또는 Agent-as-tool (도구를 쓰는 Agent는 Material Reviewer 하나뿐이며, 그 도구는 다른 Agent가 아니라 결정적 함수와 VLM 호출이다)
- RPA 과제 병렬 실행
- 사용자 계정·실행 이력 데이터베이스
- Notion 기존 페이지 검색·중복 탐지·update
- 음성 화자 분리와 실시간 스트리밍

현재 단계에서는 명시적 코드 orchestration이 분기, 재시도, 사용자 승인, 외부 쓰기 정책을
한 파일에서 확인하기 가장 쉽다. 위 기능이 실제 요구사항이 될 때 모듈 경계를 유지한 채
확장한다.
