"""Analyst-confirmed term mappings carried from one interview to the next.

A glossary is usually only known after a first analysis: the analyst reviews the
terms the model had to interpret (for example "이알피" read as ERP), confirms them,
and later interviews, answer reviews and speech-to-text reuse them as hints.
"""

from __future__ import annotations

import json

from meeting_agent.schemas import PipelineResult, RpaBusinessAnalysisBatch, RpaBusinessAnalysisReport

SEPARATORS = ("=", "→", "->")
MAX_TERM_WORDS = 2
MAX_STANDARD_LENGTH = 20
STT_HINT_LIMIT = 300


def parse_glossary(text: str) -> dict[str, str]:
    """Read "원문 표현 = 표준 용어" lines; blank lines and lines without a separator are skipped."""

    glossary: dict[str, str] = {}
    for line in text.splitlines():
        for separator in SEPARATORS:
            spoken, found, standard = line.partition(separator)
            if found and spoken.strip() and standard.strip():
                glossary[spoken.strip()] = standard.strip()
                break
    return glossary


def format_glossary(glossary: dict[str, str]) -> str:
    return "\n".join(f"{spoken} = {standard}" for spoken, standard in glossary.items())


def _reports(result: PipelineResult) -> list[RpaBusinessAnalysisReport]:
    if isinstance(result.report, RpaBusinessAnalysisBatch):
        return list(result.report.reports)
    if isinstance(result.report, RpaBusinessAnalysisReport):
        return [result.report]
    return []


def glossary_candidates(result: PipelineResult) -> dict[str, str]:
    """Term interpretations from the analysis that the glossary does not hold yet."""

    candidates: dict[str, str] = {}
    for report in _reports(result):
        for item in report.interpretations:
            # A glossary entry maps a word to a term; phrase-level readings stay in the notes.
            is_term = (
                item.kind == "용어"
                and len(item.original.split()) <= MAX_TERM_WORDS
                and len(item.interpreted) <= MAX_STANDARD_LENGTH
                and not item.interpreted.rstrip().endswith((".", "다"))
            )
            if is_term and item.original not in result.glossary:
                candidates.setdefault(item.original, item.interpreted)
    return candidates


def glossary_hint(glossary: dict[str, str] | None, limit: int = STT_HINT_LIMIT) -> str:
    """Short vocabulary hint for speech-to-text; whole terms only, within ``limit`` characters."""

    hint = "용어:"
    for term in dict.fromkeys((glossary or {}).values()):
        if len(hint) + len(term) + 2 > limit:
            break
        hint += f" {term},"
    return hint.rstrip(",") if hint != "용어:" else ""


def glossary_block(glossary: dict[str, str] | None) -> str:
    """Prompt section with the glossary, or nothing when there is none."""

    if not glossary:
        return ""
    return (
        "\n\n분석가가 확인한 용어집입니다. 원문 표현을 해석하는 힌트로만 쓰고, 사실의 근거로 쓰지 마세요.\n"
        f"<glossary>\n{json.dumps(glossary, ensure_ascii=False, indent=2)}\n</glossary>"
    )
