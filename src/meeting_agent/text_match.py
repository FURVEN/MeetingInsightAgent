"""Find a quoted excerpt in source text regardless of spacing and punctuation.

Speech-to-text output and hand-typed transcripts have irregular spacing and
punctuation, and models tend to tidy both when they copy a quote. Every letter
and digit must still match, so this is not fuzzy matching; it only ignores the
characters a transcript gets wrong most often.
"""

from __future__ import annotations

import re

FRAGMENT_BREAK = re.compile(r"\n+|…|\.\.\.")


def _letters(text: str) -> tuple[str, list[int]]:
    """Lower-cased letters and digits of ``text`` with each one's original index."""

    kept: list[str] = []
    positions: list[int] = []
    for index, char in enumerate(text):
        if char.isalnum():
            kept.append(char.lower())
            positions.append(index)
    return "".join(kept), positions


def locate(quote: str, text: str) -> str | None:
    """Return the span of ``text`` that ``quote`` copies, exactly as written in ``text``.

    ``None`` when the quote has no letters or digits, or its letters do not appear
    in order and contiguously in ``text``.
    """

    needle, _ = _letters(quote)
    if not needle:
        return None
    if quote.strip() and quote.strip() in text:
        return quote.strip()  # verbatim copies keep their own punctuation
    haystack, positions = _letters(text)
    start = haystack.find(needle)
    if start < 0:
        return None
    return text[positions[start] : positions[start + len(needle) - 1] + 1]


def locate_all(quote: str, text: str) -> str | None:
    """Like :func:`locate`, for a quote that joins separate passages with line breaks or "…".

    Every passage must be in ``text``; the spans are returned joined by a line break.
    """

    whole = locate(quote, text)
    if whole:
        return whole  # one continuous passage, even if the model broke the line
    fragments = [part for part in FRAGMENT_BREAK.split(quote) if any(c.isalnum() for c in part)]
    if len(fragments) < 2:
        return None
    spans = [locate(part, text) for part in fragments]
    return None if None in spans else "\n".join(spans)
