# Meeting Insight Agent

RPA 분석가가 인터뷰 녹음이나 전사문에서 과제별 업무분석서 초안을 만들고, 현업에 다시 물어볼 질문을 정리하는 도구다. 일반 회의록도 작성할 수 있다.

실제 프로젝트에서 과제별 분석 내용을 짧게 브리핑하고 초안을 작성할 때 AI를 활용했다. 이 앱에서는 여러 과제가 섞인 인터뷰를 올리면 과제마다 어떤 업무 단계와 예외가 논의됐는지 정리하고, 분석가가 원문을 대조하며 초안을 검토할 수 있다.

## 바로 써보기

브라우저에서 설치 없이 인터뷰 전사문을 분석해 보세요. [Streamlit 앱 열기](https://meetinginsightagent.streamlit.app/)

1. 아래 샘플 전사문의 내용을 복사하세요. [두 과제가 담긴 RPA 인터뷰 샘플](samples/sample_multi_rpa_transcript.txt)
2. 앱에서 **RPA 업무분석 → 직접 붙여넣기**를 선택하고 전사문을 붙여넣으세요. API 키 입력을 요청하면 사이드바의 **API 설정**에 OpenAI API 키를 입력하세요.
3. **분석 시작**을 누르면 거래내역 다운로드와 대사 업무의 결과를 과제별로 볼 수 있습니다. 결과를 보관하려면 세션을 닫기 전에 Markdown으로 다운로드하거나 Notion에 저장하세요.

## 다음 인터뷰에서 이어서 작업하기

1. 결과 화면에서 **이어서 작업할 파일 저장**을 누른다. JSON 파일에는 이전 전사문, 분석 결과, 보충 답변, 편집한 후속 항목이 들어 있으므로 인터뷰 자료와 같은 기준으로 보관한다.
2. 다음 방문에서 **지난 분석 이어서 열기**로 JSON을 불러온다. 기존 Markdown만 있다면 이전 초안으로 열 수 있다.
3. **다음 인터뷰 자료 추가**에서 새 녹음이나 전사문을 올리고 **기존 초안과 비교**를 누른다. 변경안의 이전 문구와 새 원문을 확인하고 반영할 항목만 선택한다. 승인한 변경은 보고서의 후속 인터뷰 섹션에 누적된다.
4. 세션 종료 전 갱신된 작업 파일을 다시 다운로드한다. 공유할 문서는 Markdown이나 Notion으로 저장한다.

## 현업 자료로 보완하기 (Material Reviewer Agent)

현업이 보낸 샘플 엑셀·CSV와 화면 캡처로 개발 착수 체크리스트의 빈칸을 채운다. 이 앱에서 유일하게 도구를 골라 쓰며 여러 턴 반복하는 Agent다.

1. 결과 화면의 **현업 자료로 보완 (Agent)**에서 자료를 올리고 **자료 검토**를 누른다. 진행 상자에 Agent가 고른 순서대로 "📄 샘플.xlsx 읽는 중", "🖼 화면 읽는 중"이 쌓인다.
2. Agent는 미확인 항목에 맞는 자료를 골라 엑셀·CSV는 시트·열 이름·형식을, 화면 캡처는 메뉴 경로·입력 필드·버튼을 읽고 항목별 변경안을 만든다.
3. 변경안마다 출처(파일·시트·화면 영역)와 Agent가 실제로 본 글자가 표시된다. 도구 결과에 없는 글자를 근거로 든 변경안은 자동으로 제외된다.
4. 반영할 변경안만 체크해 **선택한 내용 반영**을 누르면 답변 반영과 같은 경로로 체크리스트·본문이 갱신되고 질문이 다시 계산된다. 질문 시트에는 "자료 확인"으로 남는다.

표의 값은 형식만 전송한다(예: `2026-01-05`→`9999-99-99`, `홍길동`→`한글3자`). 화면 캡처는 원본이 전송되므로 개인정보를 가린 뒤 올린다. 시험용 가상 자료는 `samples/materials/`에 있다.

## 주요 기능

- 음성 파일 업로드 및 OpenAI STT 전사
- 전사문 `.txt`, `.md` 업로드 및 직접 붙여넣기
- 기존 전사문 사용 시 STT를 호출하지 않는 비용·시간 절감 경로
- 한 입력에서 순서대로 설명된 여러 RPA 과제 자동 분리
- 과제별 독립 분석·검증·Reviewer 질문
- 회의 유형 자동 분류
- 회의록 결과 상단에 결정사항·Action Item·담당·기한 미정·미해결 질문 수와 담당·기한을 정해야 할 Action Item 표시
- Pydantic 구조화 출력 기반 회의록 생성
- OpenAI Agents SDK의 역할별 Agent와 Pydantic 구조화 출력
- 코드 기반 orchestration과 최대 1회 자동 수정
- Markdown 화면 출력 및 다운로드
- 기본 회의록과 RPA 업무분석 양식 선택
- RPA 핵심 누락사항 자동 검토 및 사용자 추가 질문
- 답변 반영 후 재검토하는 Human-in-the-loop 흐름
- 선택적 Notion 게시와 게시 실패 격리
- 차단 경고 확인 후 사용자가 실행하는 Notion 수동 게시
- Agent별 호출 시간과 입력·출력 토큰 실행 정보
- UI에서 OpenAI API 키 입력 가능

## 통합 RPA 인터뷰 분석

RPA 업무분석 양식을 선택하고, 알고 있는 과제명을 한 줄에 하나씩 입력한다. 음성 파일, 전사문 파일, 붙여넣기에서 모두 사용할 수 있다. 일부만 입력하거나 비워도 된다. 분석 후 첫 탭에서 연결된 과제와 추가 발견 과제, 원문에서 확인되지 않은 입력명을 확인한다.

분류가 모호한 발언은 원문을 확인해 과제에 배정한다. 과제별 후속 정리에서 인용을 펼치고 질문·자료 요청 문구를 편집한 뒤 필요한 항목만 Markdown으로 내려받는다. 보충 질문에 답하거나 ‘현업 확인 필요’로 보류할 수 있다. 편집 내용은 현재 브라우저 세션에 보관한다.

## Architecture

현재 모듈 구조, 기본 회의록·RPA Human-in-the-loop·Notion 수동 게시 흐름은
[`outputs/ARCHITECTURE_AND_FLOW_KO.md`](outputs/ARCHITECTURE_AND_FLOW_KO.md)에
Mermaid 구조도와 흐름도로 정리되어 있다.

```text
Streamlit UI
  → Service
  → MeetingWorkflow (명시적 코드 orchestration)
      → 입력 방식 분기
          ├─ 음성 → 입력 검증 → OpenAI 음성 전사
          └─ 전사문 파일/붙여넣기 → STT 건너뛰기
      → 전사문 검증
      → Meeting Classifier Agent
      → RPA 양식이면 RPA Task Segmenter Agent
      → Meeting Writer 또는 RPA Business Analyst Agent
      → 회의록 검증
      → 필요 시 Report Validation Reviser Agent
      → RPA 양식이면 RPA Completeness Reviewer Agent
          → 승인 또는 사용자 추가 질문
          → RPA Answer Enricher Agent → 재검토
      → Markdown 변환
      → 선택적 Notion 게시
```

## 준비 사항

- Python 3.11 이상
- OpenAI API 키
- 선택 사항: 사용자가 연결할 Notion Integration Token과 부모 페이지 URL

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
OPENAI_CHAT_MODEL=gpt-5.6-terra
OPENAI_TRANSCRIBE_MODEL=gpt-transcribe
```

분석 모델 기본값은 `gpt-5.6-terra`이다. 화면의 모델 설정에서 `gpt-6.1-sol`도 선택할 수 있다.
`OPENAI_CHAT_MODEL`을 두 모델 중 하나로 설정하면 화면에서 해당 모델이 먼저 선택된다.
응답 속도를 위해 reasoning effort는 모델이 지원하는 최저값으로 고정한다. `gpt-5.6-terra`를 `low`로 올려도 샘플 비교에서 품질은 나아지지 않고 자동 수정만 늘어, effort 대신 프롬프트와 코드 규칙으로 `gpt-6.1-sol`과의 차이를 줄였다(2026-11-30). `gpt-5.6-terra`는 `none`(지원값 none·low·medium·high·xhigh·max, 지정하지 않으면 medium, 2026-11-30 확인), `gpt-6.1-sol`은 `low`다. 현업 자료 보완의 화면 읽기(VLM)도 분석 모델을 쓴다.

Notion은 사용자가 화면의 `Notion 연결` 영역에 다음 값을 직접 입력한다.

- 본인의 Notion Integration Token
- 생성 결과를 넣을 부모 Notion 페이지 URL

앱은 URL에서 Page ID를 자동 추출하고, 생성된 Markdown을 부모 페이지 아래 새 하위 페이지로 한 번에 만든다. Markdown의 첫 번째 `# 제목`이 Notion 페이지 제목으로 사용된다. 입력값은 현재 Streamlit 세션 메모리에서만 사용하며 파일에 저장하지 않는다. `Notion 입력 지우기` 또는 세션 종료 시 더 이상 사용하지 않는다.

사용자는 부모 페이지의 `••• → Add connections`에서 본인의 Integration을 연결해야 한다. 현재 게시에는 `Insert content` 권한만 사용한다.

공용 실행환경에서 관리자가 기본 Notion 연결을 제공해야 하는 경우에만 `.env` fallback을 사용할 수 있다.

```text
ENABLE_NOTION_PUBLISH=true
NOTION_TOKEN=
NOTION_PARENT_PAGE_ID=
```

## 실행

```powershell
uv run streamlit run app.py
```

또는:

```powershell
.venv\Scripts\python -m streamlit run app.py
```

## Streamlit Community Cloud 배포

배포된 앱의 사용자는 Python, FFmpeg 또는 별도 프로그램을 설치하지 않는다.
Streamlit Community Cloud가 배포 과정에서 다음 파일을 읽어 서버 의존성을 자동 설치한다.

- `requirements.txt`: 현재 Python 프로젝트와 OpenAI·Agents SDK·Notion·Streamlit 의존성
- `packages.txt`: 25MB 초과 음성을 분할하기 위한 FFmpeg
- `.streamlit/config.toml`: 음성 파일 업로드 상한 50MB

GitHub 저장소는 Private으로 유지해도 배포할 수 있으며, 저장소 공개 범위와 앱 공개 범위는
별도로 설정한다. 소수 사용자만 쓸 때는 앱을 Private으로 두고 이메일로 초대하고, 링크를
받은 사람이 로그인 없이 사용해야 할 때만 Streamlit 앱을 Public으로 전환한다.

배포 절차는 다음과 같다.

1. [Streamlit Community Cloud](https://share.streamlit.io/)에 GitHub 계정으로 로그인한다.
2. Private 저장소 접근 권한을 허용하고 `FURVEN/MeetingInsightAgent`를 선택한다.
3. Branch는 `main`, Main file path는 `app.py`로 지정한다.
4. Advanced settings에서 Python 3.11을 선택한다.
5. 서버 공용 `OPENAI_API_KEY`, `NOTION_TOKEN`, `NOTION_PARENT_PAGE_ID`는 등록하지 않는다.
6. 배포 후 Sharing에서 앱을 Private으로 유지하거나 필요한 경우에만 Public으로 변경한다.

이 앱은 각 사용자가 화면에 자신의 OpenAI API Key와 Notion 연결 정보를 입력하는 방식이다.
공용 서버 키를 등록하면 Public 앱 방문자가 관리자 키를 간접적으로 사용할 수 있으므로,
공용 키를 제공하려는 별도 운영 정책과 인증 장치가 없는 한 Streamlit Secrets도 비워 둔다.
업로드 파일은 처리 중 임시 디스크에만 저장하고 작업 직후 삭제하며, 서버 재시작 후 유지할
데이터베이스나 영구 파일 저장소는 사용하지 않는다.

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

목표는 RPA 개발 착수 전, 현업에 다시 묻지 않고 막힘 없이 개발할 수 있는 업무정의서다. 원문에 있는 개발 정보를 최대한 옮기고, 남은 공백은 체크리스트와 현업 확인 질문으로 드러낸다. 과제마다 다음 순서로 작성한다.

- 요약: 개발 준비도(체크리스트 확인 수/11), 수행 주기, 월 처리량, 건당 처리시간, 업무 목적
- 확인 필요 사항: 개발 전에 확인할 체크리스트 항목과 추가 확인 질문
- 1\. 개발 착수 체크리스트: 항목마다 상태(확인됨·일부 확인·미확인·해당 없음), 확인된 내용, 추가로 확인할 내용을 목록으로 표시
- 2\. 업무 개요: 업무명, 부서, 담당자, 발생 조건, 사용 시스템, 입출력 데이터
- 3\. 현행 업무(AS-IS): 요약과 단계별 표. 언급된 화면·메뉴 경로와 조작 대상을 포함한다
- 4\. 업무 규칙과 예외: 예외는 `상황 → 처리 방법`으로 쓴다. 번호는 화면의 근거 항목(`업무 규칙 2` 등)과 같다
- 5\. 자동화 범위: 대상·제외
- 6\. 보안·선행조건
- 7\. 후속조치
- 부록. 도입 검토: 자동화 가능성, 현행 문제점, 기대효과, 리스크

개발 착수 체크리스트의 11개 항목은 다음과 같다: 실행 조건·일정, 시스템 접속·인증, 화면·메뉴 경로, 입력 자료 명세, 산출물 명세, 판단 기준, 예외 처리, 결과·오류 알림, 처리량·소요시간, 테스트 환경·데이터, 개인정보·보안. 미확인·일부 확인 항목은 현업 확인 질문과 자료 요청(화면 녹화, 입력·산출물 샘플)으로 자동 생성된다. 앱의 답변 폼은 한 번에 핵심 질문 5개만 보여주지만, '현업 확인 정리' 탭의 다운로드에는 모든 질문이 과제와 주제별로 들어가므로 현업에 한 번에 보낼 수 있다.

실제 전사문은 음성 인식 오류(예: 이알피, 씨에스브이), 구어체, 지시어, 화자 구분 없는 질문·답변이 섞여 있다. 분석은 이런 표현을 문맥으로 해석해 본문을 채우되 원문에 없는 사실은 만들지 않고, 질문·제안 발언은 사실로 쓰지 않는다. 해석한 표현은 과제마다 '원문 해석 메모'에 원문과 함께 남기며, 확신이 낮은 해석은 '원문 해석 확인' 질문으로 질문 시트에 들어간다.

용어집은 보통 첫 분석 뒤에 만든다. 결과 화면의 '용어집'에 분석에서 해석한 용어가 후보로 채워지므로 `원문 표현 = 표준 용어` 형식으로 확인해 저장한다. 저장한 용어집은 작업 파일에 남고, 다음 인터뷰 자료의 음성 전사·변경점 비교, 답변 반영, 새 분석의 해석 힌트로 쓰인다. 이미 아는 용어가 있으면 입력 화면의 '용어집 (선택)'에 먼저 적을 수도 있다. `samples/sample_messy_rpa_transcript.txt`로 확인할 수 있다.

인터뷰에서 언급되지 않은 목록은 "해당 사항 없음"이 아니라 "인터뷰에서 확인되지 않음"으로 표시한다. 없다고 확인된 것과 아직 묻지 않은 것을 구분하기 위해서다.

여러 과제를 분석하면 문서 맨 앞에 과제별 개발 준비도, 확인 필요 건수, 처리량, 처리시간, 자동화 가능성을 비교하는 과제 요약표를 둔다. 화면에서는 같은 요약표 아래에 과제별 탭으로 분석서와 원문 근거를 함께 보여주고, 현업 확인 질문이 있으면 요약표 바로 아래에 표시한다.

한 개의 녹음 또는 전사문에서 여러 과제를 순서대로 설명하면 `T01`, `T02` 형식으로 자동 분리하여 과제별 분석서를 생성한다. 기본 한도는 10개이며 `.env`의 `MAX_RPA_TASKS`로 조정할 수 있다.

RPA 양식은 일반적인 업무분석 구조만 사용한다. 별도 사내 참고 링크나 그 안의 실제 내용은 읽거나 저장하지 않으며, 전사문에 없는 값은 추측하지 않고 `미정` 또는 빈 목록으로 표시한다.

### RPA Reviewer Agent

RPA 업무분석서를 만든 뒤 자동화 범위, 실제 업무 단계, 사람의 판단·승인, 예외, 시스템, 입출력, 보안·권한, 처리량 등 중요한 정보가 충분한지 검토한다.

- 중요한 누락이 있으면 단일·다과제 모두 한 라운드 전체 최대 5개의 질문을 표시한다.
- 다과제 입력은 각 과제의 우선 질문을 먼저 배치하고, 한도를 넘은 질문 수를 경고로 알린다.
- 사용자가 답하면 기존 전사문을 재사용해 분석서에 반영하고 다시 검토한다.
- 질문은 기본 최대 2회이며 `MAX_CLARIFICATION_ROUNDS`로 조정할 수 있다.
- 사용자는 모르는 항목을 비워 두고 `미정으로 계속`할 수 있다.
- 필수 확인사항이 남으면 Markdown 초안은 제공하지만 Notion 자동 게시는 차단한다.
- 사용자는 차단 사유를 확인하는 체크박스에 동의한 뒤 `경고를 무시하고 Notion에 수동 게시` 버튼으로 현재 초안을 게시할 수 있다. 수동 해제 사실은 실행 결과에 남는다.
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
실제 Notion 계정 End-to-End 검증은 Integration Token과 연결된 부모 페이지가 있는 환경에서 별도로 수행해야 한다.

## 데이터 및 보안 주의사항

- 업로드한 음성과 전사문은 분석을 위해 OpenAI API로 전송된다.
- 업로드 음성은 요청별 임시 파일로 저장하고 처리 후 삭제한다.
- 업로드한 전사문 파일과 붙여넣기 텍스트는 별도 파일로 저장하지 않는다.
- 현업 자료 보완에서 표의 값은 형식만 전송하고, 화면 캡처는 원본이 전송된다. 자료 원본은 작업 파일에 저장하지 않는다.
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

- `outputs/CODEX_DEVELOPMENT_SPEC_KO.md`: 현재 코드와 일치하는 Codex용 단일 설계·개발 명세서
- `outputs/ARCHITECTURE_AND_FLOW_KO.md`: 모듈 구조도, 실행 흐름도, 상태·데이터 생명주기

Agent 실행 방식은 공식 [Agents SDK 문서](https://developers.openai.com/api/docs/guides/agents), [Agent 정의 문서](https://developers.openai.com/api/docs/guides/agents/define-agents), [orchestration 문서](https://developers.openai.com/api/docs/guides/agents/orchestration)를 기준으로 구현했다. 음성 입력은 [파일 전사 문서](https://developers.openai.com/api/docs/guides/speech-to-text)를 따른다.
