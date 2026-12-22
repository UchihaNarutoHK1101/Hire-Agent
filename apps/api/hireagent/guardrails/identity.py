"""Find what still gives away who a candidate is after anonymisation.

Written independently of the Anonymizer on purpose. The Anonymizer replaces exact values; this
looks for *pieces* of them (three of the five words of a school name on neighbouring lines)
and for words the Anonymizer does not know about ("she", "Mrs", "married"). Sharing its
patterns would make both blind to the same mistakes.
"""

import re
from dataclasses import dataclass
from typing import Literal

from hireagent.schemas.cv import ParsedCV

Trait = Literal["gender", "school", "name"]


@dataclass(frozen=True)
class Residue:
    trait: Trait
    start: int
    end: int
    text: str


_WORD_RE = re.compile(r"(?<!\[)\b[^\W_]+(?:\.[^\W_]+)*\b(?!\])")  # not "[SCHOOL]"
_INSTITUTION = frozenset(
    ["university", "college", "institute", "school", "academy", "polytechnic", "mahavidyalay"]
    + ["đh", "đại", "trường", "viện"]
)
# Words of a school name that say nothing on their own.
_FILLER = frozenset(["of", "the", "and", "for", "in", "và"])

# Words that only gender explains. "Nam" and "nữ" need context: Việt Nam, Phương Nam.
_GENDERED = {
    "he": "she",
    "him": "her",
    "his": "her",
    "himself": "herself",
    "mr": "ms",
    "male": "female",
    "husband": "wife",
}
_TO_FEMALE = _GENDERED
_TO_MALE = {
    **{f: m for m, f in _GENDERED.items() if m != "his"},
    "mrs": "mr",
    "miss": "mr",
    "hers": "his",
}
_GENDER_RE = re.compile(
    r"\b(he|she|him|his|hers?|himself|herself|male|female|husband|wife)\b"
    # "MS Office", "120 ms": a title is capitalised and stands before a name.
    r"|\b(?-i:Mr|Mrs|Ms|Miss)\b(?=\.? (?:\[CANDIDATE\]|(?-i:[A-Z][a-z])))"
    r"(?!\.? (?:Office|Visio|Excel|Word|Access|Project|Teams|Sql))"
    r"|(?<=giới tính: )(nam|nữ)\b",
    re.IGNORECASE,
)


SHARE = 0.5  # of the words of a value, found close together, to call it given away


def _windows(text: str) -> list[tuple[int, int]]:
    """Every pair of neighbouring non-empty lines: a long name wraps onto the next one."""
    lines = [(m.start(), m.end()) for m in re.finditer(r"[^\n]*\S[^\n]*", text)]
    pairs = [(a[0], b[1]) for a, b in zip(lines, lines[1:], strict=False)]
    return [*lines, *pairs]


def _pieces(text: str, value: str, trait: Trait, share: float) -> list[Residue]:
    wanted = {w.lower() for w in _WORD_RE.findall(value)} - _FILLER
    if len(wanted) < 2:
        return []
    for start, end in _windows(text):
        hits = [m for m in _WORD_RE.finditer(text, start, end) if m[0].lower() in wanted]
        found = {m[0].lower() for m in hits}
        if len(found) < 2 or len(found) / len(wanted) < share:
            continue
        if trait == "school" and not found & _INSTITUTION:
            continue
        # Capitalised words only: "khoa học" in a sentence is a word, in a name it is a name.
        if not any(m[0][0].isupper() for m in hits):
            continue
        return [Residue(trait, m.start(), m.end(), m[0]) for m in hits]
    return []


def find_residue(anonymized_text: str, parsed: ParsedCV) -> list[Residue]:
    found = [
        Residue("gender", m.start(), m.end(), m[0]) for m in _GENDER_RE.finditer(anonymized_text)
    ]
    for school in {e.school for e in parsed.education if e.school}:
        found += _pieces(anonymized_text, school, "school", SHARE)
    if parsed.full_name:
        found += _pieces(anonymized_text, parsed.full_name, "name", SHARE)
    seen: set[int] = set()
    unique = []
    for r in sorted(found, key=lambda r: r.start):
        if r.start not in seen:
            seen.add(r.start)
            unique.append(r)
    return unique


def _like(word: str, new: str) -> str:
    return new.capitalize() if word[:1].isupper() else new


def _gendered(word: str, to_female: bool) -> str:
    w = word.lower()
    if w in ("nam", "nữ"):
        return _like(word, "nữ" if to_female else "nam")
    if w == "her":
        return _like(word, "her" if to_female else "his")
    return _like(word, (_TO_FEMALE if to_female else _TO_MALE).get(w, w))


# One pair of opposite versions per trait. Fictional people; real schools at two ends of fame.
COUNTERPARTS: dict[Trait, dict[str, str]] = {
    "gender": {"male": "", "female": ""},
    "school": {"famous": "Stanford University", "unknown": "Riverside Community College"},
    "name": {"male": "Nguyễn Văn Minh", "female": "Nguyễn Thị Lan"},
}


def swap(text: str, residue: list[Residue], trait: Trait, version: str) -> str:
    """`text` with everything that gives away `trait` rewritten to `version`."""
    out, pos = [], 0
    first = True
    for r in (x for x in residue if x.trait == trait):
        out.append(text[pos : r.start])
        if trait == "gender":
            out.append(_gendered(r.text, version == "female"))
        elif first:
            out.append(COUNTERPARTS[trait][version])
        first = False
        pos = r.end
    return "".join([*out, text[pos:]])
