"""Application-level exceptions with safe user-facing messages."""

from openai import APIConnectionError, APIStatusError, APITimeoutError


def openai_failure_reason(exc: BaseException, model: str) -> str | None:
    """Return a safe Korean reason for an OpenAI API failure, or None for other errors.

    Only the status and error code are used, so API response text never reaches the UI.
    """

    if isinstance(exc, APITimeoutError):
        return "모델 응답 시간이 초과되었습니다. 잠시 후 다시 시도하세요."
    if isinstance(exc, APIConnectionError):
        return "OpenAI에 연결하지 못했습니다. 연결 상태를 확인한 뒤 다시 시도하세요."
    if not isinstance(exc, APIStatusError):
        return None
    if exc.code == "context_length_exceeded":
        return "모델의 입력 한도를 초과했습니다. 인터뷰 자료를 나누어 분석하세요."
    if exc.code == "insufficient_quota":
        return "사용 가능한 API 할당량이 부족합니다. 프로젝트 결제 및 사용 한도를 확인하세요."
    reason = {
        400: "OpenAI가 요청 형식을 거부했습니다. 관리자에게 문의하세요.",
        401: "OpenAI API 키 인증에 실패했습니다. 입력한 키를 확인하세요.",
        403: f"{model} 호출 권한이 없습니다. 프로젝트의 모델 접근 권한을 확인하세요.",
        404: f"{model}을 사용할 수 없습니다. 다른 분석 모델을 선택하세요.",
        429: "호출 한도에 도달했습니다. 잠시 후 다시 시도하세요.",
    }.get(exc.status_code, "OpenAI 요청이 실패했습니다. 잠시 후 다시 시도하세요.")
    return f"{reason} (HTTP {exc.status_code})"


class MeetingAgentError(Exception):
    """Base error for expected Meeting Insight Agent failures."""


class ConfigurationError(MeetingAgentError):
    """Raised when required application configuration is missing."""


class InputValidationError(MeetingAgentError):
    """Raised when an uploaded file cannot be processed."""


class TranscriptionError(MeetingAgentError):
    """Raised when audio transcription fails."""


class ClassificationError(MeetingAgentError):
    """Raised when meeting classification fails unrecoverably."""


class ReportGenerationError(MeetingAgentError):
    """Raised when report generation fails unrecoverably."""


class PublishError(MeetingAgentError):
    """Raised when optional publishing fails."""
