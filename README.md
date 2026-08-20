# Meeting Insight Agent

회의 음성 또는 기존 전사문을 받아 회의 유형·결정사항·Action Item과 RPA 업무분석서를 구조화하는 LangGraph 기반 PoC다.

## 주요 기능

- 음성 파일 업로드 및 OpenAI STT 전사
- 전사문 `.txt`, `.md` 업로드 및 직접 붙여넣기
- 기존 전사문 사용 시 STT를 호출하지 않는 비용·시간 절감 경로
- 한 입력에서 순서대로 설명된 여러 RPA 과제 자동 분리
- 과제별 독립 분석·검증·Reviewer 질문
- 회의 유형 자동 분류
- Pydantic 구조화 출력 기반 회의록 생성
- LangGraph 조건 분기와 최대 1회 자동 수정
- Markdown 화면 출력 및 다운로드
- 기본 회의록과 RPA 업무분석 양식 선택
- RPA 핵심 누락사항 자동 검토 및 사용자 추가 질문
- 답변 반영 후 재검토하는 Human-in-the-loop 흐름
- 선택적 Notion 게시와 게시 실패 격리
- UI에서 OpenAI API 키 입력 가능

## Architecture

```text
Streamlit UI
  → Service
  → LangGraph
      → 입력 방식 분기
          ├─ 음성 → 입력 검증 → OpenAI 음성 전사
          └─ 전사문 파일/붙여넣기 → STT 건너뛰기
      → 전사문 검증
      → 회의 유형 분류
      → RPA 양식이면 전체 과제 구간 분리
      → 회의록 또는 과제별 RPA 분석서 생성
      → 회의록 검증
      → 필요 시 1회 수정
      → RPA 양식이면 Reviewer Agent 검토
          → 승인 또는 사용자 추가 질문
          → 답변 반영 후 재검토
      → Markdown 변환
      → 선택적 Notion 게시
```

## 준비 사항

- Python 3.11 이상
- OpenAI API 키
- 선택 사항: Notion Integration Token과 Database ID

API 키는 다음 두 방식 중 하나로 제공한다.

1. 실행 화면의 비밀번호 입력란에 입력
2. `.env` 파일의 `OPENAI_API_KEY`에 입력

화면 입력값은 현재 Streamlit 세션 메모리에서만 사용하며 코드, 로그, 결과 파일에 저장하지 않는다. `.env`는 버전 관리에서 제외되어 있다.

## 설치

### uv 사용

```powershell
uv sync --extra dev
```

### 일반 Python 사용

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

## 설정

필요하면 예시 파일을 복사해 `.env`를 만든다.

```powershell
Copy-Item .env.example .env
```

기본 모델은 다음과 같으며 UI 또는 `.env`에서 변경할 수 있다.

```text
OPENAI_CHAT_MODEL=gpt-5.6-sol
OPENAI_TRANSCRIBE_MODEL=gpt-transcribe
```

분석 모델 기본값은 최신 최고 품질 계열인 `gpt-5.6-sol`이다. 호출 비용과 속도를
조절하려면 화면의 모델 설정에서 `gpt-5.6-terra`(균형) 또는
`gpt-5.6-luna`(비용·처리량 우선)로 바꿀 수 있다. GPT-5.6 전환 전과 같은
응답 특성을 유지하기 위해 추론 강도는 `none`으로 명시한다.

Notion은 기본적으로 꺼져 있다. 사용하려면 `.env`에 다음 값을 설정한다.

```text
ENABLE_NOTION_PUBLISH=true
NOTION_TOKEN=
NOTION_DATA_SOURCE_ID=
NOTION_TITLE_PROPERTY=Name
```

최신 Notion API 기준으로 `NOTION_DATA_SOURCE_ID` 사용을 권장한다. 기존 환경을 위해 `NOTION_DATABASE_ID`도 지원한다. 제목 속성명은 대상 data source의 실제 title 속성에 맞춰 설정한다.

## 실행

```powershell
uv run streamlit run app.py
```

또는:

```powershell
.venv\Scripts\python -m streamlit run app.py
```

브라우저에서 API 키를 입력하고 다음 입력 방식 중 하나를 선택한다.

- 음성 파일: 50MB 이하의 `mp3`, `wav`, `m4a`, `mp4`, `webm`
- 전사문 파일: 2MB 이하의 UTF-8 또는 CP949 `txt`, `md`
- 직접 붙여넣기: 화면의 전사문 입력란에 텍스트 입력

전사문 파일 또는 직접 붙여넣기를 선택하면 OpenAI STT 호출 없이 전사문 검증부터 시작한다. 이후 회의록 생성, RPA Reviewer, Markdown과 Notion 게시 흐름은 음성 입력과 동일하다.

OpenAI 전사 API는 요청 파일당 25MB 제한이 있으므로 25MB 초과 음성은 FFmpeg로
20분 단위 MP3 구간을 만든 뒤 순서대로 전사한다. 앞 구간의 마지막 문맥은 다음
구간의 전사 프롬프트에 전달하며, 임시 음성 구간은 작업 직후 자동 삭제한다.
큰 음성 파일을 사용하려면 실행 환경에서 `ffmpeg` 명령을 사용할 수 있어야 한다.

## 결과 양식

화면에서 다음 양식 중 하나를 선택할 수 있다.

### 기본 회의록

- 회의 개요
- 주요 안건과 결정사항
- Action Item
- 리스크와 미해결 질문

### RPA 업무분석

- 업무 기본정보와 업무 목적
- 현행 업무(AS-IS) 요약 및 단계별 프로세스
- 사용 시스템과 입출력 데이터
- 업무 규칙과 예외사항
- 현행 문제점
- 자동화 대상 및 제외 범위
- 자동화 가능성 및 기대효과
- 리스크, 보안·개인정보·권한 고려사항
- 선행조건, 추가 확인사항, 후속조치

한 개의 녹음 또는 전사문에서 여러 과제를 순서대로 설명하면 `T01`, `T02` 형식으로 자동 분리하여 과제별 분석서를 생성한다. 기본 한도는 10개이며 `.env`의 `MAX_RPA_TASKS`로 조정할 수 있다.

RPA 양식은 일반적인 업무분석 구조만 사용한다. 별도 사내 참고 링크나 그 안의 실제 내용은 읽거나 저장하지 않으며, 전사문에 없는 값은 추측하지 않고 `미정` 또는 빈 목록으로 표시한다.

### RPA Reviewer Agent

RPA 업무분석서를 만든 뒤 자동화 범위, 실제 업무 단계, 사람의 판단·승인, 예외, 시스템, 입출력, 보안·권한, 처리량 등 중요한 정보가 충분한지 검토한다.

- 중요한 누락이 있으면 단일 과제는 최대 5개, 다과제 입력은 과제별 최대 3개의 질문을 표시한다.
- 사용자가 답하면 기존 전사문을 재사용해 분석서에 반영하고 다시 검토한다.
- 질문은 기본 최대 2회이며 `MAX_CLARIFICATION_ROUNDS`로 조정할 수 있다.
- 사용자는 모르는 항목을 비워 두고 `미정으로 계속`할 수 있다.
- 필수 확인사항이 남으면 Markdown 초안은 제공하지만 Notion 자동 게시는 차단한다.
- Reviewer의 의미 검토 호출이 실패하면 코드 기반 필수 항목 검사로 대체한다.

다과제 분석을 Notion에 게시하면 통합 Markdown 전체를 Notion 페이지 1개에 입력하고 해당 링크를 표시한다.

## 테스트

```powershell
uv run pytest
uv run python -m compileall app.py src
```

일반 Python 환경에서는 다음을 사용한다.

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python -m compileall app.py src
```

자동 테스트는 OpenAI와 Notion을 모두 Mock 처리하므로 실제 API 키나 네트워크를 사용하지 않는다.

## 데이터 및 보안 주의사항

- 업로드한 음성과 전사문은 분석을 위해 OpenAI API로 전송된다.
- 업로드 음성은 요청별 임시 파일로 저장하고 처리 후 삭제한다.
- 업로드한 전사문 파일과 붙여넣기 텍스트는 별도 파일로 저장하지 않는다.
- 로그에는 API 키, 음성 Byte, 전사문 전체를 남기지 않는다.
- 발표 전에는 비식별화된 짧은 샘플 음성을 사용한다.
- API 키, 음성, 전사문, 생성 회의록을 Git에 추가하지 않는다.

## 현재 제한사항

- 화자 분리를 지원하지 않는다.
- 실시간 녹음과 스트리밍을 지원하지 않는다.
- RAG와 사내 문서 검색을 지원하지 않는다.
- 사용자 계정과 실행 이력을 저장하지 않는다.
- Notion 본문은 제목, 문단, 목록 위주로 단순 변환한다.
- Notion은 통합 Markdown을 새 페이지 하나로 게시하며 중복 탐지·Update는 지원하지 않는다.
- 실제 API End-to-End 검증에는 사용자가 발급한 API 키가 필요하다.

## 설계 문서

- `outputs/CODEX_IMPLEMENTATION_SPEC.md`: Codex 실행용 구현 명세서
- `outputs/meeting-agent-development-design.md`: 제품 및 상세 설계서
- `outputs/RPA_REVIEWER_AGENT_DESIGN.md`: RPA 누락 검토·질문·답변 반영 상세 설계
- `outputs/MULTI_TASK_RPA_POC_DESIGN.md`: 다과제 자동 분리·과제별 분석 PoC 설계
- `outputs/NOTION_INTEGRATION_GAP_ANALYSIS.md`: Notion 공식 API 기준 부족 기능과 우선순위

OpenAI 호출 방식은 공식 [Structured Outputs 문서](https://developers.openai.com/api/docs/guides/structured-outputs)와 [파일 전사 문서](https://developers.openai.com/api/docs/guides/speech-to-text)를 기준으로 구현했다.
