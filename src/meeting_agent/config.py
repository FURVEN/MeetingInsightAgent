"""Environment-backed settings for the Meeting Insight Agent."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from meeting_agent.errors import ConfigurationError


CHAT_MODELS = ("gpt-5.6-terra", "gpt-6.1-sol")

NOTION_PAGE_ID_PATTERN = re.compile(
    r"(?i)([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32})"
)


def normalize_notion_page_id(value: str) -> str:
    """Extract and normalize a Notion page ID from an ID or copied page URL."""

    candidate = value.strip()
    if not candidate:
        raise ConfigurationError("부모 Notion 페이지 URL을 입력해 주세요.")

    search_target = candidate
    if "://" in candidate:
        parsed = urlparse(candidate)
        hostname = (parsed.hostname or "").lower()
        is_notion_host = hostname in {"notion.so", "notion.com"} or any(
            hostname.endswith(f".{domain}") for domain in ("notion.so", "notion.com")
        )
        if parsed.scheme not in {"http", "https"} or not is_notion_host:
            raise ConfigurationError("Notion 페이지 URL 형식을 확인해 주세요.")
        search_target = parsed.path

    matches = NOTION_PAGE_ID_PATTERN.findall(search_target)
    if not matches:
        raise ConfigurationError("Notion 페이지 URL에서 Page ID를 찾지 못했습니다.")

    compact = matches[-1].replace("-", "").lower()
    return (
        f"{compact[:8]}-{compact[8:12]}-{compact[12:16]}-"
        f"{compact[16:20]}-{compact[20:]}"
    )


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    openai_api_key: SecretStr | None = None
    openai_chat_model: str = CHAT_MODELS[0]
    openai_transcribe_model: str = "gpt-transcribe"
    # Model that reads screen captures for the material reviewer; empty uses the analysis model.
    openai_vision_model: str = ""

    enable_notion_publish: bool = False
    notion_token: SecretStr | None = None
    notion_parent_page_id: str | None = None

    max_report_retries: int = Field(default=1, ge=0, le=3)
    max_clarification_rounds: int = Field(default=2, ge=1, le=3)
    max_rpa_tasks: int = Field(default=10, ge=1, le=30)
    min_transcript_length: int = Field(default=30, ge=1)
    openai_timeout_seconds: float = Field(default=120.0, ge=10.0, le=600.0)
    log_level: str = "INFO"
    upload_dir: Path = Path("work/uploads")

    def resolve_openai_api_key(self, override: str | None = None) -> str:
        """Return an API key from the UI override or environment."""

        if override and override.strip():
            return override.strip()
        if self.openai_api_key:
            value = self.openai_api_key.get_secret_value().strip()
            if value:
                return value
        raise ConfigurationError(
            "OpenAI API 키가 필요합니다. 화면에 입력하거나 OPENAI_API_KEY를 설정해 주세요."
        )

    def resolve_chat_model(self, override: str | None = None) -> str:
        value = (override or self.openai_chat_model).strip()
        if not value:
            raise ConfigurationError("텍스트 분석 모델 이름을 입력해 주세요.")
        return value

    def resolve_vision_model(self, chat_model: str) -> str:
        return self.openai_vision_model.strip() or chat_model

    def resolve_transcribe_model(self, override: str | None = None) -> str:
        value = (override or self.openai_transcribe_model).strip()
        if not value:
            raise ConfigurationError("음성 전사 모델 이름을 입력해 주세요.")
        return value

    def with_session_notion(
        self,
        token: str,
        parent_page: str,
    ) -> "Settings":
        """Return a request-scoped copy using credentials entered in the UI."""

        clean_token = token.strip()
        clean_parent_page_id = (
            normalize_notion_page_id(parent_page) if parent_page.strip() else None
        )
        return self.model_copy(
            update={
                "enable_notion_publish": bool(clean_token and clean_parent_page_id),
                "notion_token": SecretStr(clean_token) if clean_token else None,
                "notion_parent_page_id": clean_parent_page_id,
            }
        )

    @property
    def notion_available(self) -> bool:
        """Whether optional Notion publishing has all required settings."""

        return bool(
            self.enable_notion_publish
            and self.notion_token
            and self.notion_token.get_secret_value().strip()
            and self.notion_parent_page_id
            and self.notion_parent_page_id.strip()
        )

    @property
    def notion_parent(self) -> dict[str, str]:
        if self.notion_parent_page_id and self.notion_parent_page_id.strip():
            return {
                "type": "page_id",
                "page_id": self.notion_parent_page_id.strip(),
            }
        return {}
