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
# A language level is in the rubric but is not a skill to look for: "IELTS 6.5" is above "B1".
_LEVELS = frozenset({"a1", "a2", "b1", "b2", "c1", "c2"})
# "IELTS 6.5" is full evidence for a language, however short, but only for a language.
_LANGUAGE_RE = re.compile(
    r"\b(?:english|japanese|korean|chinese|french|german|foreign language|ngoại ngữ"
    r"|tiếng (?:anh|nhật|hàn|trung|pháp|đức))\b",
    re.IGNORECASE,
)
_CERTIFICATE_RE = re.compile(
    r"\b(?:ielts|toeic|toefl|vstep|jlpt|topik|hsk|delf|[abc][12])\b", re.IGNORECASE
)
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
            claimed |= {w.lower() for w in words(clause)} & (skills - _CONCEPTS - _LEVELS)
    return claimed


def evidence_warnings(
    score: int,
    quotes: Sequence[str],
    reasoning: str,
    cv_text: str,
    *,
    skills: set[str],
    criterion: str = "",
    suspect_spans: Sequence[str] = (),
) -> list[EvidenceWarning]:
    """`quotes` are the verified ones; `skills` come from the rubric (keywords.skill_terms)."""
    out: list[EvidenceWarning] = []
    if score >= HIGH_SCORE:
        certified = _LANGUAGE_RE.search(criterion) and any(map(_CERTIFICATE_RE.search, quotes))
        longest = max((len(normalise(q)) for q in quotes), default=0)
        if longest < MIN_QUOTE_CHARS and not certified:
            out.append("short_quote")
        # The model quotes three passages at most, so a skill that is in the CV but not in a quote
        # is normal, even when it is the only one named (HA-42: 9 of 9 such marks were wrong).
        cv = normalise(cv_text)
        if any(s not in cv for s in _skills_claimed(reasoning, skills)):
            out.append("skill_not_quoted")
    if score > 0 and any(
        quote_in_text(q, span) or quote_in_text(span, q) for q in quotes for span in suspect_spans
    ):
        out.append("suspect_text")
    return out
