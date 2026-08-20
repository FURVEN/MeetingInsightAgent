"""Deterministic transcript quality checks."""

from __future__ import annotations

import re
from collections import Counter

from meeting_agent.schemas import WorkflowState


def _normalized_segments(transcript: str) -> list[str]:
    segments = re.split(r"[\n.!?。！？]+", transcript)
    return [
        re.sub(r"\s+", " ", value).strip().lower()
        for value in segments
        if value.strip()
    ]


def validate_transcript(state: WorkflowState, min_length: int) -> dict:
    transcript = state.get("transcript", "").strip()
    warnings: list[str] = []

    valid = bool(transcript) and len(transcript) >= min_length
    if not transcript:
        warnings.append("전사 결과가 비어 있습니다.")
    elif len(transcript) < min_length:
        warnings.append(
            f"전사문이 너무 짧습니다({len(transcript)}자). 최소 {min_length}자 이상이 필요합니다."
        )

    segments = _normalized_segments(transcript)
    if len(segments) >= 3:
        _, most_common_count = Counter(segments).most_common(1)[0]
        if most_common_count / len(segments) >= 0.6:
            warnings.append(
                "같은 문장이 과도하게 반복되어 음성 품질 확인이 필요합니다."
            )

    return {
        "transcript": transcript,
        "transcript_valid": valid,
        "transcript_warnings": warnings,
        "current_step": "transcript_validated",
    }
