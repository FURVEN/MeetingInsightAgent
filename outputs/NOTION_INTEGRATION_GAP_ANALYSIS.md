# Notion 단순 Markdown 게시 설계 및 Gap 분석

## 1. 확정된 PoC 범위

Notion은 업무 데이터베이스나 과제 관리 시스템이 아니라 최종 Markdown을 전달하는 출력 채널로만 사용한다.

```text
다과제 RPA 분석 완료
→ 통합 Markdown 생성
→ Notion 빈 페이지 1개 생성
→ Markdown 전체로 페이지 본문 교체
→ 페이지 URL 1개 반환
```

과제별 별도 페이지, Relation/Rollup, 템플릿 선택, 업무분석 필드별 속성 매핑은 구현 범위에서 제외한다.

## 2. 현재 구현

- `NOTION_DATA_SOURCE_ID` 사용을 권장하며 레거시 `NOTION_DATABASE_ID`도 지원한다.
- data source의 title 속성명은 `NOTION_TITLE_PROPERTY`로 설정한다.
- `pages.create`로 제목만 있는 빈 페이지를 생성한다.
- 생성된 page ID로 `pages.update_markdown`을 호출한다.
- `replace_content.new_str`에 로컬 통합 Markdown 전체를 전달한다.
- 게시 성공 시 URL 하나만 반환한다.
- RPA 필수 확인사항이 남으면 게시를 실행하지 않는다.
- 생성 또는 Markdown 입력이 실패해도 로컬 Markdown 결과는 유지한다.

## 3. 공식 API 확인

Notion 공식 Markdown 콘텐츠 API는 `PATCH /v1/pages/{page_id}/markdown`에서 페이지 전체 내용을 Markdown으로 교체하는 `replace_content`를 지원한다. 공식 문서는 전체 교체가 필요할 때 `replace_content` 사용을 권장한다. [Update a page's content as markdown](https://developers.notion.com/reference/update-page-markdown)

data source에 페이지를 만들 때는 `parent.data_source_id`를 사용하고, 페이지 속성 키는 실제 data source 스키마와 일치해야 한다. [Create a page](https://developers.notion.com/reference/post-page), [Working with databases](https://developers.notion.com/guides/data-apis/working-with-databases)

Markdown 콘텐츠 변경에는 대상 페이지에 대한 `update content` capability가 필요하며, 권한이 없으면 403 오류가 발생한다. 큰 변경은 비동기 실행도 지원하지만 현재 PoC는 동기 실행을 사용한다. [Update a page's content as markdown](https://developers.notion.com/reference/update-page-markdown)

## 4. 남은 필수 확인사항

| 우선순위 | 확인사항 | 현재 영향 | 대응 |
|---|---|---|---|
| P0 | 실제 data source ID와 title 속성명 | 잘못 설정하면 페이지 생성 실패 | 테스트용 data source에서 연결 진단 |
| P0 | Integration의 insert/update content 권한 | 생성 또는 Markdown 입력 시 403 가능 | Developer Portal과 페이지 연결 권한 확인 |
| P0 | 실제 자격 증명 End-to-End 테스트 | Mock만으로 실제 워크스페이스 호환성을 증명할 수 없음 | 비민감 샘플 Markdown으로 1회 게시 |
| P1 | 페이지 생성 후 Markdown 입력 실패 | 제목만 있는 빈 페이지가 남을 수 있음 | 실패 시 생성 page ID를 경고에 포함하거나 삭제/재시도 정책 추가 |
| P1 | 429·5xx 재시도 | 일시 오류에도 게시 실패 | 제한된 지수 백오프 재시도 추가 |
| P2 | 동일 결과 재게시 | 실행할 때마다 새 페이지 생성 | 필요할 때만 request ID 기반 중복 방지 추가 |

## 5. 제외해도 되는 기존 복잡성

현재 요구사항에서는 다음 기능이 필요하지 않다.

- 과제별 Notion 페이지 N개 생성
- 요약 페이지와 과제 페이지 Relation
- 부서·담당자·자동화 가능성 속성 매핑
- Notion 데이터베이스 query 기반 upsert
- 사내 Notion 템플릿 선택 및 비동기 적용 대기
- 자체 Markdown-to-block 변환
- 표를 Notion table block으로 직접 변환
- 블록 100개 단위 분할 전송

공식 Markdown 콘텐츠 API가 Markdown 표와 문서 구조를 처리하므로 기존의 한 줄 단위 블록 변환과 100블록 잘림 문제는 제거되었다.

## 6. 실패 정책

```text
페이지 생성 실패
→ 분석 결과 유지
→ Notion 설정·권한 확인 경고

페이지 생성 성공 + Markdown 입력 실패
→ 분석 결과 유지
→ 제목만 있는 빈 페이지가 남을 수 있음을 경고

게시 성공
→ 생성된 Notion URL 표시
```

현재 Adapter는 두 실패를 동일한 사용자 경고로 격리한다. 빈 페이지 정리 자동화는 PoC 이후 기능이다.

## 7. 완료 판단

코드와 Mock 테스트 기준으로 다음 항목은 완료되었다.

- 페이지 생성과 Markdown 전체 입력이 각각 한 번 호출된다.
- 다과제 결과도 페이지 한 개에 통합된다.
- 기존 Markdown 표를 삭제하거나 줄 단위로 잘라내지 않는다.
- Notion 실패가 분석 결과를 삭제하지 않는다.

실제 Notion 자격 증명과 테스트용 data source로 페이지가 생성되고 Markdown 표까지 정상 표시되는 것을 확인해야 실제 연동 검증 완료로 판단한다.
