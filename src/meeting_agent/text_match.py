"""Find a quoted excerpt in source text regardless of spacing and punctuation.

Speech-to-text output and hand-typed transcripts have irregular spacing and
punctuation, and models tend to tidy both when they copy a quote. Every letter
and digit must still match, so this is not fuzzy matching; it only ignores the
characters a transcript gets wrong most often.
"""

from __future__ import annotations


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
