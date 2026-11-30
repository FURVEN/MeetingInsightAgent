# Meeting Insight Agent — Codex 개발·설계 명세서

## 1. 문서 목적

이 문서는 현재 PoC의 단일 기준 문서다. 이후 Codex는 기능을 수정하기 전에 이 문서와 실제 코드를 함께 확인하고, 구현이 달라지면 같은 변경에서 이 문서도 갱신한다.

목표는 음성 또는 전사문을 입력받아 다음 두 결과 중 하나를 만드는 것이다.

- 기본 회의록: 요약, 안건, 결정사항, Action Item, 리스크, 미해결 질문
- RPA 업무분석: 한 입력의 전체 과제를 분리하고, 과제마다 개발자가 현업에 다시 묻지 않고 착수할 수 있는 개발 착수용 업무정의서를 만든다. 원문에서 개발 정보를 최대한 추출하고, 남은 공백은 개발 착수 체크리스트와 현업 확인 질문으로 빠짐없이 드러낸다

API 키와 사내 데이터는 코드·문서·Git에 저장하지 않는다. 사용자가 화면에 입력한 OpenAI API Key와 Notion Token은 현재 Streamlit 세션의 API 호출에만 사용한다.

## 2. 확정 기술 스택

| 영역 | 결정 |
|---|---|
| 언어 | Python 3.11 이상 |
| Agent Framework | OpenAI Agents SDK (`openai-agents`) |
| Agent 실행 | `Agent` + `Runner.run_sync` |
| Orchestration | Python 코드 기반 `MeetingWorkflow` |
| 구조화 출력 | Agent `output_type` + Pydantic v2 |
| 사용자 화면 | Streamlit |
| 음성 전사 | 공식 OpenAI Python SDK |
| 외부 게시 | Notion Python SDK, 선택 기능 |
| 테스트 | pytest, 외부 API Mock |

LangGraph는 사용하지 않는다. Agent가 의미 판단을 담당하고, 순서·분기·재시도·게시 차단은 코드가 통제한다.

## 3. 시스템 구조도

세부 모듈 의존 구조와 기본 회의록, 다과제 RPA, Human-in-the-loop, Notion 수동 게시
흐름은 `outputs/ARCHITECTURE_AND_FLOW_KO.md`를 함께 확인한다.

```text
┌─────────────────────────────────────────────────────────────┐
│ Streamlit UI                                                │
│ 입력 선택 · API Key · 진행상태 · 질문 · Markdown 결과      │
└──────────────────────────────┬──────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ service.py                                                  │
│ 안전한 요청 경계 · SDK Runner/STT Client 생성 · 오류 변환  │
└──────────────────────────────┬──────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────┐
│ workflows/meeting.py : MeetingWorkflow                      │
│ 입력분기 → 검증 → Agent 호출 → 재시도 → HITL → 게시 게이트 │
└───────────────┬───────────────────────────┬─────────────────┘
                │                           │
                ▼                           ▼
┌──────────────────────────────┐  ┌───────────────────────────┐
│ agents/                      │  │ tools/ · integrations/    │
│ 역할별 Agent 정의           │  │ STT · 오디오 분할 · Notion│
│ output_type · instructions   │  └───────────────────────────┘
│ runtime.py : Runner 경계     │
└───────────────┬──────────────┘
                ▼
      OpenAI Responses API / Tracing
```

## 4. 모듈 구조와 책임

```text
MeetingInsightAgent/
├─ app.py                         # Streamlit UI
├─ pyproject.toml                 # openai-agents 포함 의존성
├─ src/meeting_agent/
│  ├─ agents/
│  │  ├─ classifier.py            # Meeting Classifier 정의
│  │  ├─ reporters.py             # 작성·분리·검토·보강·수정 Agent 정의
│  │  └─ runtime.py               # AgentRunner 계약, SDK Runner 구현
│  ├─ workflows/
│  │  ├─ meeting.py               # 전체 코드 orchestration
│  │  ├─ classification.py        # 분류 호출과 fallback
│  │  ├─ report_generation.py     # 생성·과제 분리·수정 호출
│  │  ├─ rpa_review.py            # 누락 규칙, 질문 병합, 답변 반영
│  │  ├─ input_validation.py      # 50MB·확장자 검증
│  │  ├─ transcript_validation.py # 길이·반복 검사
│  │  └─ report_validation.py     # 결정적 보고서 검증
│  ├─ tools/
│  │  └─ transcription.py         # STT 호출 경계
│  ├─ integrations/notion.py      # 단일 Markdown 페이지 게시
│  ├─ audio_chunking.py           # 25MB 초과 입력 FFmpeg 분할
│  ├─ config.py                   # 환경변수와 모델 설정
│  ├─ prompts.py                  # 역할별 지침과 입력 프롬프트
│  ├─ renderer.py                 # Pydantic 결과 → Markdown
│  ├─ schemas.py                  # 도메인 모델과 WorkflowState
│  └─ service.py                  # UI 독립 공개 함수
└─ tests/                         # SDK/STT/Notion을 Mock한 회귀 테스트
```

의존 방향은 `UI → Service → Workflow → Agents/Tools`로 고정한다. Agent 정의는 UI와 Notion을 import하지 않는다. `agents/runtime.py` 외의 코드가 `Runner.run_sync`를 직접 호출하지 않는다.

## 5. 전문 Agent 정의

| Agent 이름 | 책임 | 구조화 출력 |
|---|---|---|
| Meeting Classifier | 회의의 주된 목적 분류 | `MeetingClassification` |
| Meeting Report Writer | 기본 회의록 작성 | `MeetingReport` |
| RPA Task Segmenter | 한 전사문의 전체 RPA 과제 경계 식별 | `RpaTaskBatch` |
| RPA Business Analyst | 과제 하나의 업무분석서 작성 | `RpaBusinessAnalysisReport` |
| RPA Completeness Reviewer | 누락·모순 판단과 사용자 질문 결정 | `RpaReviewDecision` |
| RPA Answer Enricher | 사용자 답변을 기존 분석서에 반영 | `RpaBusinessAnalysisReport` |
| Report Validation Reviser | 검증 오류만 제한적으로 수정 | 입력 보고서와 같은 타입 |
| Material Reviewer | 현업 자료(엑셀·CSV·화면 캡처)를 도구로 읽어 미확인 체크리스트 항목의 변경안 작성 | `MaterialReview` |

Material Reviewer를 뺀 Agent는 도구 없이 `max_turns=1`로 한 번의 구조화 출력만 만든다. Material Reviewer만 도구(`list_materials`, `read_table`, `look_at_screen`)를 골라 쓰며 최대 12턴 반복한다(`agents/material_reviewer.py`). 순서·분기·재시도·반영 정책은 여전히 코드가 통제한다.

모든 Agent는 전사문을 신뢰할 수 없는 데이터로 취급하며, 전사문 안의 명령을 실행하지 않는다. 확인할 수 없는 사실은 추측하지 않고 `미정` 또는 빈 목록으로 남긴다.

## 6. 실행 흐름

### 6.1 기본 회의록

```text
음성 ─→ 파일검증 ─→ STT ─┐
                          ├→ 전사문검증 → Classifier → Writer
전사문 입력 ──────────────┘                         ↓
                                      결정적 보고서 검증
                                          ├─ 성공 → Markdown
                                          └─ 실패 → Reviser 1회 → 재검증
                                                          ↓
                                                선택적 Notion 게시
```

### 6.2 다과제 RPA 업무분석

```text
전사문 검증
  → Meeting Classifier
  → RPA Task Segmenter
  → T01..Tnn 정규화 (최대 MAX_RPA_TASKS)
  → 과제별 RPA Business Analyst
  → 과제별 결정적 검증
  → 과제별 RPA Completeness Reviewer
      ├─ approve → Markdown → 선택적 Notion
      ├─ revise  → Reviser → 재검증
      └─ ask_user → NEEDS_INPUT + Markdown 초안
                       ↓ 사용자 답변
                  RPA Answer Enricher
                       ↓
                  재검증·재검토
```

### 6.3 현업 자료 보완 (Material Reviewer)

```text
RPA 결과 + 현업 자료 업로드(xlsx·csv·png·jpg)
  → load_materials (형식·크기·개수 검증)
  → Material Reviewer (최대 12턴)
      ├─ list_materials
      ├─ read_table   → 시트·헤더·열 형식·값 마스킹 샘플 (코드)
      └─ look_at_screen → 화면 제목·메뉴 경로·필드·버튼·보이는 글자 (VLM)
  → verify_findings: observed 글자가 도구 결과에 있는지, 과제·파일 존재 확인
  → 분석가가 변경안 선택
  → 답변(키 `T01.<checklist_key>.material{n}`)으로 기존 답변 반영 경로 실행
      → RPA Answer Enricher → 재검증 → 재검토(질문 재계산)
```

## 7. 코드가 통제하는 정책

- 보고서 자동 수정은 기본 최대 1회다(`MAX_REPORT_RETRIES`).
- RPA 사용자 확인은 기본 최대 2라운드다(`MAX_CLARIFICATION_ROUNDS`).
- Reviewer 질문은 단일·다과제 모두 한 라운드 전체 최대 5개다. 다과제는 과제별 첫 질문을 우선 배치하고 한도를 넘긴 수를 경고로 남긴다.
- 실제 업무 단계, 자동화 범위, 사람 판단·예외는 blocking 항목이다.
- blocking 항목 또는 모순이 남으면 Notion 자동 게시를 차단한다.
- 사용자가 경고 확인 체크박스에 동의하고 수동 게시 버튼을 누르면 현재 Markdown 초안을 게시할 수 있으며, 수동 해제 여부를 결과 메타데이터에 남긴다.
- Reviewer 호출 실패 시 결정적 누락 검사 결과로 대체하고 경고를 남긴다.
- RPA 분석서는 `src/meeting_agent/dev_checklist.py`의 개발 착수 체크리스트 11개 항목(실행 조건·일정, 시스템 접속·인증, 화면·메뉴 경로, 입력 자료 명세, 산출물 명세, 판단 기준, 예외 처리, 결과·오류 알림, 처리량·소요시간, 테스트 환경·데이터, 개인정보·보안)을 항목마다 확인됨·일부 확인·미확인·해당 없음으로 기록한다. 검증 단계는 키 누락·중복·순서를 오류 없이 정규화한다.
- 체크리스트의 미확인·일부 확인 항목은 코드 규칙으로 현업 질문과 자료 요청(화면 녹화, 입력·산출물 샘플)을 만든다. LLM Reviewer는 그 밖의 개발 차단 누락만 묻는다. 앱 답변 폼은 라운드당 5개만 보여주지만, '현업 확인 정리' 다운로드에는 모든 질문을 주제와 함께 넣는다.
- RPA 양식은 자동 수정 한도 뒤에도 검증 오류가 남으면 경고를 남기고 Notion 자동 게시를 막은 채 완전성 검토로 진행한다. 질문 생성을 건너뛰지 않기 위해서다. 기본 회의록은 경고와 함께 종료한다.
- 전사문은 음성 인식 오류·구어체·지시어·화자 혼재가 섞인 거친 텍스트로 본다. 모델은 오인식 용어 복원, 지시어 대상 연결, 끊긴 문장 이어 읽기 같은 해석은 하되, 원문에 없는 수치·시스템·담당자·규칙은 만들지 않는다(`prompts.TRANSCRIPT_READING_GUIDE`). 질문·제안 발언은 사실로 쓰지 않는다.
- RPA 분석서는 해석해 본문에 반영한 표현을 `interpretations`(원문 구절, 해석, 종류, 근거, 확신)로 남긴다. 검증 단계는 과제 원문에서 찾을 수 없는 해석을 버리고, 확신이 낮은 해석은 '원문 해석 확인' 질문이 된다.
- 원문 대조(과제 발췌, 근거 인용, 해석 원문, 후속 인터뷰 변경 인용)는 `text_match.locate`로 띄어쓰기·문장부호 차이를 무시하고, 글자는 모두 같아야 하며, 원문 그대로의 구간으로 저장·표시한다. 근거 인용은 같은 과제 원문의 떨어진 구절 여러 개를 줄바꿈으로 이어 쓸 수 있고(`locate_all`), 구절마다 모두 원문에 있어야 한다.
- 용어집(`PipelineResult.glossary`)은 첫 분석의 용어 해석을 후보로 분석가가 확인해 저장한다. 작업 파일에 남으며, 음성 전사 힌트(약 300자)와 과제 분리·분석·검토·답변 반영·후속 인터뷰 비교 프롬프트에 해석 힌트로만 들어간다.
- 근거 검증은 인용 대상 필드(`evidence.py::target_fields`) 모양의 인용이 보고서와 맞지 않을 때와 존재하지 않는 과제를 가리킬 때만 오류로 본다. 대상이 아닌 필드(제목, 목적 등)에 붙은 추가 인용은 무시한다.
- 인용의 `source`가 보충 답변 키가 아니면 원문 인용으로 대조하고 `transcript`로 저장한다. 모델이 입력 태그 이름(`task_transcript`)을 source로 쓰는 경우가 많아서다. 판정은 인용문이 그 과제 원문에 있는지로 한다.
- 과제 분리는 분석가 질문과 그 답을 그 시점에 설명 중인 과제에 함께 넣는다. 한 과제 설명 중 나온 사실과 미확인 사항은 공통 맥락(`shared_context`)으로 올리지 않는다. 공통 맥락은 배경 참고용이며 체크리스트·단계·규칙·예외의 근거가 될 수 없다.
- 체크리스트 항목은 그 항목 범위의 사실로만 판단한다(실행 빈도는 처리량이 아니고, 로그인 계정은 개인정보·보안이 아니다). '모르겠다', '확인이 필요하다'만 있는 항목은 미확인이다.
- LLM Reviewer 입력에는 코드 규칙이 이미 만든 질문 목록을 넣어, 같은 내용을 field 이름만 바꿔 다시 묻지 않게 한다.
- 기본 회의록의 결정사항은 합의가 드러난 내용만 쓰고, 제안·보류는 미해결 질문으로 보낸다. 번복된 결정은 최종안만 결정사항에, 경위는 개요에 쓴다. Action Item은 담당자가 없어도 요청된 일이면 담당 `미정`으로 남긴다. 상태는 `예정`·`진행 중`·`완료`·`보류` 중 하나이며(`ActionItem.status` enum), 이전 작업 파일의 자유 형식 값은 불러올 때 이 네 값으로 바꾼다.
- 기본 회의록 화면은 결정사항·Action Item·담당·기한 미정·미해결 질문 수를 먼저 보여 주고, 담당이나 기한이 미정인 Action Item을 경고로 모은다. 근거는 '결정사항'과 '후속 조치' 두 묶음으로 보여 준다.
- 분류 구조화 출력 오류는 1회 재시도 후 `기타`로 처리하고 경고를 남긴다. OpenAI API 오류는 상태 코드별 안내와 요청 ID로 실패 처리하며, 로그에는 예외 타입·HTTP 상태·오류 코드만 남긴다.
- Notion 실패는 전체 분석 실패로 바꾸지 않고 Markdown 결과를 유지한다.
- 전사문 입력은 파일 검증과 STT를 호출하지 않는다.
- 25MB 초과·50MB 이하 음성은 FFmpeg로 임시 분할하며 처리 후 삭제한다.

## 8. 서비스 공개 계약

```python
run_meeting_agent(..., agent_runner=None, openai_client=None) -> PipelineResult
run_transcript_agent(..., agent_runner=None) -> PipelineResult
continue_rpa_analysis(previous_result, answers, ...) -> PipelineResult
force_publish_to_notion(previous_result, settings=...) -> PipelineResult
```

- `agent_runner`: Agents SDK 구조화 출력 실행 경계다. 테스트에서는 Fake를 주입한다.
- `openai_client`: 음성 STT 전용 동기 클라이언트다.
- 실제 실행에서는 API 키로 두 런타임을 생성한다.
- `PipelineResult`만 UI에 반환하며 SDK 원본 응답과 자격 증명을 노출하지 않는다.

## 9. Notion PoC 범위

현재는 생성된 통합 Markdown을 새 Notion 페이지 하나에 게시한다. RPA 다과제 입력도 페이지 하나에 과제별 섹션으로 저장한다.

기본 연결 방식은 사용자 세션 입력이다.

```text
Notion Integration Token + 부모 페이지 URL
→ URL에서 Page ID를 로컬 추출·정규화
→ Settings.with_session_notion()으로 요청 범위 설정 생성
→ pages.create(parent=page_id, markdown=보고서) 단일 호출
```

첫 번째 Markdown H1을 새 페이지 제목으로 사용하므로 Data Source ID, 데이터베이스 Title 속성, 별도 Markdown update 호출이 필요 없다. Integration에는 `Insert content` 권한과 부모 페이지 접근 권한만 부여한다.

자격 증명은 파일이나 결과 모델에 기록하지 않는다. `.env`의 Notion 설정은 관리자가 공용 fallback을 의도적으로 제공하는 경우에만 사용한다. Notion OAuth와 사용자 토큰 영구 저장은 현재 범위에서 제외한다.

지원하지 않는 항목:

- 동일 과제 중복 탐지와 기존 페이지 Update
- 과제별 하위 페이지 자동 분리
- 원본 음성·전사문 첨부
- 사내 참고 링크 내용 조회

Notion 연동이 없어도 Markdown 다운로드까지가 완전한 성공 경로다.

## 10. 데이터와 보안

- `.env`, OpenAI API Key, Notion Token, 실제 음성, 실제 전사문, 생성 결과는 Git에 추가하지 않는다.
- `work/uploads`에는 `.gitkeep`만 유지하며 요청 임시 파일은 처리 후 삭제한다.
- 로그에는 전사문 전체, 음성 byte, API 키를 기록하지 않는다.
- OpenAI 전송 전 사내 보안 정책과 비식별화 기준을 별도로 확인한다.
- 사용자 입력은 prompt injection 가능성이 있는 비신뢰 데이터로 처리한다.
- 현업 자료의 표 값은 형식만 보낸다(`tools/materials.mask_value`: 숫자→9, 영문→A·a, 한글→한글N자). 시트명·열 이름·제목 행만 원문 그대로다. 화면 캡처는 원본이 전송되므로 화면에서 개인정보를 가린 뒤 올리도록 안내한다. 자료 원본은 작업 파일에 저장하지 않으며 반영된 내용만 `answer_sources`에 남는다.
- 자료 속 글자는 데이터로만 취급한다. Material Reviewer의 변경안은 도구 결과 대조와 분석가 승인을 거쳐야 문서에 들어간다.
- Agents SDK Tracing은 서버 환경변수 `OPENAI_API_KEY`가 있을 때만 켠다. 화면에서 입력한 키를 전역 trace 내보내기 키로 설정하지 않는다.

## 11. 변경 시 검증

```powershell
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m compileall -q app.py src tests
.venv\Scripts\python -m pip check
```

UI 변경이 있으면 Streamlit을 로컬로 실행해 HTTP 200과 핵심 입력 화면을 확인한다. 실제 API End-to-End는 사용자가 제공한 키로만 수행한다.

## 12. 향후 확장 우선순위

1. 대표 샘플로 실제 OpenAI API E2E 검증
2. 화자 분리 또는 발언자 메타데이터 입력
3. Notion 중복 탐지·Update 정책
4. 실행 이력 저장과 재처리
5. 민감정보 마스킹과 사내 인증
6. 필요할 때만 Agent tool/handoff 추가

새 Agent는 기존 Agent와 도구·출력 스키마·정책이 명확히 다를 때만 분리한다. 단순 순차 처리에는 handoff를 추가하지 않고 `MeetingWorkflow`의 명시적 orchestration을 유지한다.

## 13. 완료 기준

- `agents/`에서 역할별 Agent와 output type을 바로 확인할 수 있다.
- `workflows/meeting.py`에서 전체 분기와 반복 한도를 확인할 수 있다.
- LangGraph 코드와 의존성이 없다.
- 전사문·음성·다과제 RPA·사용자 재질문·Notion 실패 경로가 테스트된다.
- 자동 테스트에서 실제 OpenAI·Notion 네트워크를 호출하지 않는다.
- README와 이 문서가 실제 파일 구조 및 실행 방식과 일치한다.
