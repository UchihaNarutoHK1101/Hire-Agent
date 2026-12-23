"""Output validator: every evidence quote must appear in the CV text the Matcher saw."""

import re

from hireagent.guardrails.deobfuscate import clean_text

_TRANS = str.maketrans(
    {"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "•": " ", "…": "..."}
)
_SPACE_RE = re.compile(r"\s+")


def normalise(text: str) -> str:
    text = clean_text(text).translate(_TRANS).lower()
    return _SPACE_RE.sub(" ", text).strip(" .;,")


def quote_in_text(quote: str, text: str, min_chars: int = 4) -> bool:
    q = normalise(quote)
    if len(q) < min_chars:
        return False
    return q in normalise(text)


def valid_quotes(quotes: list[str], text: str) -> list[str]:
    return [q for q in quotes if quote_in_text(q, text)]
