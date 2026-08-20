from __future__ import annotations

import pytest

from meeting_agent.config import Settings, normalize_notion_page_id
from meeting_agent.errors import ConfigurationError, PublishError
from meeting_agent.integrations.notion import publish_report
from meeting_agent.renderer import render_report_markdown
from meeting_agent.schemas import (
    MeetingReport,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
    RpaTaskBatch,
)


PAGE_ID = "372470ae-ac6a-8080-b117-f9c711b09e8a"


class RecordingPages:
    def __init__(self, response: dict | None = None) -> None:
        self.response = response or {
            "id": "page-1",
            "url": "https://notion.example/page-1",
        }
        self.create_calls: list[dict] = []

    def create(self, **kwargs):
        self.create_calls.append(kwargs)
        return self.response


class RecordingNotion:
    def __init__(self, response: dict | None = None) -> None:
        self.pages = RecordingPages(response)


@pytest.mark.parametrize(
    "value",
    [
        PAGE_ID,
        PAGE_ID.replace("-", ""),
        "https://www.notion.so/SMART-372470aeac6a8080b117f9c711b09e8a?pvs=4",
        "https://app.notion.com/p/SMART-372470aeac6a8080b117f9c711b09e8a?source=copy_link",
    ],
)
def test_parent_page_id_is_extracted_from_id_or_url(value: str) -> None:
    assert normalize_notion_page_id(value) == PAGE_ID


@pytest.mark.parametrize("hostname", ["example.com", "evilnotion.com"])
def test_non_notion_page_url_is_rejected(hostname: str) -> None:
    with pytest.raises(ConfigurationError, match="Notion 페이지 URL 형식"):
        normalize_notion_page_id(f"https://{hostname}/372470aeac6a8080b117f9c711b09e8a")


def test_session_notion_settings_do_not_mutate_environment_settings() -> None:
    base = Settings(enable_notion_publish=False, notion_token=None)

    session = base.with_session_notion(
        "  ntn-user  ",
        "https://www.notion.so/SMART-372470aeac6a8080b117f9c711b09e8a",
    )

    assert base.notion_available is False
    assert session.notion_available is True
    assert session.notion_token.get_secret_value() == "ntn-user"
    assert session.notion_parent_page_id == PAGE_ID
    assert session.notion_parent == {"type": "page_id", "page_id": PAGE_ID}


def test_rpa_batch_is_created_as_one_markdown_child_page(
    rpa_report: RpaBusinessAnalysisReport,
    rpa_task_batch: RpaTaskBatch,
) -> None:
    batch = RpaBusinessAnalysisBatch(
        title=rpa_task_batch.title,
        shared_context=rpa_task_batch.shared_context,
        task_segments=rpa_task_batch.tasks,
        reports=[rpa_report],
    )
    settings = Settings(
        enable_notion_publish=True,
        notion_token="secret",
        notion_parent_page_id=PAGE_ID,
    )
    notion = RecordingNotion()
    markdown = render_report_markdown(batch)

    result = publish_report(markdown, settings, client=notion)

    assert result == "https://notion.example/page-1"
    assert notion.pages.create_calls == [
        {
            "parent": {"type": "page_id", "page_id": PAGE_ID},
            "markdown": markdown,
        }
    ]


def test_missing_page_url_in_create_response_is_reported(
    report: MeetingReport,
) -> None:
    settings = Settings(
        enable_notion_publish=True,
        notion_token="secret",
        notion_parent_page_id=PAGE_ID,
    )

    with pytest.raises(PublishError, match="페이지 주소"):
        publish_report(
            render_report_markdown(report),
            settings,
            client=RecordingNotion({"id": "page-1", "url": None}),
        )
