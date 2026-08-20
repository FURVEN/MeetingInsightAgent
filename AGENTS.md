# 작업공간 지침

## 주요 과제

다음 문서에 정의된 Meeting Insight Agent를 개발한다.

- `outputs/CODEX_IMPLEMENTATION_SPEC.md`
- `outputs/meeting-agent-development-design.md`

`outputs/CODEX_IMPLEMENTATION_SPEC.md`를 실제 구현의 최우선 기준으로 사용한다. 상세 개발 설계서는 제품 배경과 설계 이유를 제공한다. 두 문서가 충돌하면 구현 명세서를 따른다.

## 작업 규칙

- 구현 명세서에 적힌 MVP 단계를 순서대로 진행한다.
- 각 단계가 끝날 때마다 애플리케이션을 실행 가능한 상태로 유지한다.
- 구체적인 장애 요인이 없다면 제외 기능을 추가하거나 다른 프레임워크를 도입하지 않는다.
- Notion 게시는 선택 기능으로 유지하고 핵심 파이프라인과 분리한다.
- API 키, 토큰, 업로드 음성, 전사문, 생성된 회의록을 커밋하지 않는다.
- 자동 테스트에서는 OpenAI와 Notion 호출을 Mock 처리한다.
- 완료를 선언하기 전에 구현 명세서의 검증 명령을 실행한다.
