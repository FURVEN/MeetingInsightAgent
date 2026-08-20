"""Application-level exceptions with safe user-facing messages."""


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

