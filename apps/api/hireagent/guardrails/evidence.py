"""Output validator: every evidence quote must appear in the CV text the Matcher saw, and a high
score needs evidence that carries it (HA-39). Plain code, no LLM call.
"""

import re
from collections.abc import Sequence

from hireagent.guardrails.deobfuscate import clean_text
from hireagent.guardrails.keywords import words
from hireagent.schemas.score import EvidenceWarning

HIGH_SCORE = 4
MIN_QUOTE_CHARS = 30  # "Python, Docker" names a skill, it does not show strong use of it
# In the rubric's vocabulary, but a reason uses them in general: "good database work".
_GENERAL = """
accessibility agent ai api async await backend bi caching cd ci database design devops framework
google iac infrastructure intelligence js llm lookup ml pipeline pivot prompt responsive rest
schema styling toolkit ui vector vitals warehouse
"""
_CONCEPTS = frozenset(_GENERAL.split())
_CLAUSE_RE = re.compile(
    r"[.;\n]+(?=\s|$)|\b(?:but|though|although|however|nhưng|tuy|mặc dù)\b", re.IGNORECASE
)
_NEGATION_RE = re.compile(
    r"\b(?:no|not|without|lacks?|lacking|missing|never|không|chưa|thiếu)\b|n['’]t\b", re.IGNORECASE
)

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


def _skills_claimed(reasoning: str, skills: set[str]) -> set[str]:
    """Skills of the rubric the reason credits, leaving out the ones it says are missing."""
    claimed: set[str] = set()
    for clause in _CLAUSE_RE.split(reasoning):
        if not _NEGATION_RE.search(clause):
            claimed |= {w.lower() for w in words(clause)} & (skills - _CONCEPTS)
    return claimed


def evidence_warnings(
    score: int,
    quotes: Sequence[str],
    reasoning: str,
    cv_text: str,
    *,
    skills: set[str],
    suspect_spans: Sequence[str] = (),
) -> list[EvidenceWarning]:
    """`quotes` are the verified ones; `skills` come from the rubric (keywords.skill_terms)."""
    out: list[EvidenceWarning] = []
    if score >= HIGH_SCORE:
        if max((len(normalise(q)) for q in quotes), default=0) < MIN_QUOTE_CHARS:
            out.append("short_quote")
        # The model quotes three passages at most, so one skill that is in the CV but not in a
        # quote is normal. A mismatch: none of them is quoted, or one is not in the CV at all.
        claimed = _skills_claimed(reasoning, skills)
        quoted, cv = normalise(" | ".join(quotes)), normalise(cv_text)
        if claimed and (not any(s in quoted for s in claimed) or any(s not in cv for s in claimed)):
            out.append("skill_not_quoted")
    if score > 0 and any(
        quote_in_text(q, span) or quote_in_text(span, q) for q in quotes for span in suspect_spans
    ):
        out.append("suspect_text")
    return out
