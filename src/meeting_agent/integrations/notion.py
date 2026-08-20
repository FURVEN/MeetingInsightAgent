"""Optional Notion publishing adapter."""

from __future__ import annotations

from typing import Any

from meeting_agent.config import Settings
from meeting_agent.errors import PublishError


NOTION_API_VERSION = "2026-03-11"


def _client_for(settings: Settings, client: Any | None = None) -> Any:
    if client is not None:
        return client
    from notion_client import Client

    return Client(
        auth=settings.notion_token.get_secret_value(),
        notion_version=NOTION_API_VERSION,
    )


def _create_page(
    markdown: str,
    settings: Settings,
    client: Any,
) -> str:
    response = client.pages.create(
        parent=settings.notion_parent,
        markdown=markdown,
    )
    url = (
        response.get("url")
        if isinstance(response, dict)
        else getattr(response, "url", None)
    )
    if not url:
        raise PublishError(
            "Notion 페이지는 생성되었지만 페이지 주소를 확인하지 못했습니다."
        )
    return str(url)


def publish_report(
    markdown: str,
    settings: Settings,
    client: Any | None = None,
) -> str:
    if not settings.notion_available:
        raise PublishError("Notion 게시 설정이 완료되지 않았습니다.")

    try:
        client = _client_for(settings, client)
        url = _create_page(markdown, settings, client)
    except PublishError:
        raise
    except Exception as exc:
        raise PublishError(
            "Notion 게시에 실패했습니다. Integration 권한과 부모 페이지 연결을 확인해 주세요."
        ) from exc

    return url
