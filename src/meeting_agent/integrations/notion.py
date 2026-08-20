"""Optional Notion publishing adapter."""

from __future__ import annotations

from typing import Any

from meeting_agent.config import Settings
from meeting_agent.errors import PublishError
from meeting_agent.schemas import GeneratedReport


def _create_page(
    title: str,
    markdown: str,
    settings: Settings,
    client: Any,
) -> tuple[str, str]:
    response = client.pages.create(
        parent=settings.notion_parent,
        properties={
            settings.notion_title_property: {
                "title": [{"type": "text", "text": {"content": title[:1900]}}]
            }
        },
    )
    page_id = response.get("id") if isinstance(response, dict) else getattr(response, "id", None)
    url = response.get("url") if isinstance(response, dict) else getattr(response, "url", None)
    if not page_id or not url:
        raise PublishError("Notion 페이지는 생성되었지만 페이지 ID 또는 주소를 확인하지 못했습니다.")
    client.pages.update_markdown(
        page_id=str(page_id),
        type="replace_content",
        replace_content={"new_str": markdown},
    )
    return str(page_id), str(url)


def publish_report(
    report: GeneratedReport,
    markdown: str,
    settings: Settings,
    client: Any | None = None,
) -> str:
    if not settings.notion_available:
        raise PublishError("Notion 게시 설정이 완료되지 않았습니다.")

    try:
        if client is None:
            from notion_client import Client

            client = Client(auth=settings.notion_token.get_secret_value())

        _, url = _create_page(report.title, markdown, settings, client)
    except PublishError:
        raise
    except Exception as exc:
        raise PublishError(
            "Notion 게시에 실패했습니다. Integration 권한과 데이터 소스 설정을 확인해 주세요."
        ) from exc

    return url
