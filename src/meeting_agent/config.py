"""Environment-backed settings for the Meeting Insight Agent."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from meeting_agent.errors import ConfigurationError


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    openai_api_key: SecretStr | None = None
    openai_chat_model: str = "gpt-5.6-sol"
    openai_transcribe_model: str = "gpt-transcribe"

    enable_notion_publish: bool = False
    notion_token: SecretStr | None = None
    notion_database_id: str | None = None
    notion_data_source_id: str | None = None
    notion_title_property: str = "Name"

    max_report_retries: int = Field(default=1, ge=0, le=3)
    max_clarification_rounds: int = Field(default=2, ge=1, le=3)
    max_rpa_tasks: int = Field(default=10, ge=1, le=30)
    min_transcript_length: int = Field(default=30, ge=1)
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

    def resolve_transcribe_model(self, override: str | None = None) -> str:
        value = (override or self.openai_transcribe_model).strip()
        if not value:
            raise ConfigurationError("음성 전사 모델 이름을 입력해 주세요.")
        return value
    @property
    def notion_available(self) -> bool:
        """Whether optional Notion publishing has all required settings."""

        return bool(
            self.enable_notion_publish
            and self.notion_token
            and self.notion_token.get_secret_value().strip()
            and (
                (self.notion_data_source_id and self.notion_data_source_id.strip())
                or (self.notion_database_id and self.notion_database_id.strip())
            )
        )

    @property
    def notion_parent(self) -> dict[str, str]:
        if self.notion_data_source_id and self.notion_data_source_id.strip():
            return {
                "type": "data_source_id",
                "data_source_id": self.notion_data_source_id.strip(),
            }
        if self.notion_database_id and self.notion_database_id.strip():
            return {"database_id": self.notion_database_id.strip()}
        return {}


def response_reasoning_options(model: str) -> dict[str, dict[str, str]]:
    """Preserve the previous non-reasoning baseline on GPT-5.6 models."""

    if model.strip().lower().startswith("gpt-5.6"):
        return {"reasoning": {"effort": "none"}}
    return {}
