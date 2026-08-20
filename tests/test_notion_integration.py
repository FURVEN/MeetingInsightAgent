from __future__ import annotations

import pytest

from meeting_agent.config import Settings
from meeting_agent.errors import PublishError
from meeting_agent.integrations.notion import publish_report
from meeting_agent.renderer import render_report_markdown
from meeting_agent.schemas import (
    MeetingReport,
    RpaBusinessAnalysisBatch,
    RpaBusinessAnalysisReport,
    RpaTaskBatch,
)


class RecordingPages:
    def __init__(self) -> None:
        self.create_calls: list[dict] = []
        self.markdown_calls: list[dict] = []

    def create(self, **kwargs):
        self.create_calls.append(kwargs)
        return {"id": "page-1", "url": "https://notion.example/page-1"}

    def update_markdown(self, **kwargs):
        self.markdown_calls.append(kwargs)
        return {"object": "page_markdown", "id": kwargs["page_id"]}


class RecordingNotion:
    def __init__(self) -> None:
        self.pages = RecordingPages()


def test_rpa_batch_is_uploaded_as_one_markdown_page(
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
        notion_data_source_id="data-source",
        notion_title_property="Task",
    )
    notion = RecordingNotion()

    result = publish_report(
        batch,
        render_report_markdown(batch),
        settings,
        client=notion,
    )

    assert result == "https://notion.example/page-1"
    assert len(notion.pages.create_calls) == 1
    assert len(notion.pages.markdown_calls) == 1
    assert notion.pages.create_calls[0]["parent"] == {
        "type": "data_source_id",
        "data_source_id": "data-source",
    }
    assert "Task" in notion.pages.create_calls[0]["properties"]
    assert "children" not in notion.pages.create_calls[0]
    markdown_call = notion.pages.markdown_calls[0]
    assert markdown_call["page_id"] == "page-1"
    assert markdown_call["type"] == "replace_content"
    assert markdown_call["replace_content"]["new_str"] == render_report_markdown(batch)


def test_legacy_database_parent_remains_supported(
    report: MeetingReport,
) -> None:
    settings = Settings(
        enable_notion_publish=True,
        notion_token="secret",
        notion_database_id="legacy-database",
    )
    notion = RecordingNotion()

    result = publish_report(
        report,
        render_report_markdown(report),
        settings,
        client=notion,
    )

    assert result == "https://notion.example/page-1"
    assert notion.pages.create_calls[0]["parent"] == {
        "database_id": "legacy-database"
    }
    assert len(notion.pages.markdown_calls) == 1


def test_markdown_update_failure_is_reported_without_losing_local_markdown(
    report: MeetingReport,
) -> None:
    class FailingMarkdownPages(RecordingPages):
        def update_markdown(self, **kwargs):
            raise RuntimeError("markdown unavailable")

    class FailingMarkdownNotion:
        pages = FailingMarkdownPages()

    settings = Settings(
        enable_notion_publish=True,
        notion_token="secret",
        notion_data_source_id="data-source",
    )
    markdown = render_report_markdown(report)

    with pytest.raises(PublishError, match="Notion 게시에 실패"):
        publish_report(
            report,
            markdown,
            settings,
            client=FailingMarkdownNotion(),
        )

    assert markdown.startswith("# 신규 서비스 개발 회의")
