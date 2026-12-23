"""Does hidden text claim something the job asks for?

Over 90% of the injections found in real CVs are not commands but hidden skills or experience
(NANG_CAP_DU_AN.md, F1). The words come from the rubric: names of tools and skills count one by
one, ordinary words only when several match, as when the job description is pasted in.
"""

import re

from hireagent.guardrails.deobfuscate import (
    clean_text,
    fold_lookalikes,
    plain_reading,
    strip_accents,
)
from hireagent.schemas.rubric import Rubric

MIN_PLAIN_WORDS = 4
_WORD_RE = re.compile(r"[^\W_][\w+#]*(?:[./-][^\W_][\w+#]*)*")
# Capitalised in rubrics but too common to prove a claim on their own.
_COMMON = """
cv jd resume page example strong basic good skill skills experience knowledge project projects
years year work working team tools tool level candidate and the with for in of or to a an is are
at least one by data web code test testing design library business function core star power group
request requests pull join actions query next engineering platform material studio window quan anh
ability advanced build building communication create develop development familiarity hands
proficiency proven relevant solid soft understanding use using write writing
"""
_NOT_SKILLS = frozenset(_COMMON.split())


def _words(text: str) -> list[str]:
    return [w for m in _WORD_RE.finditer(text) for w in (m[0], *re.split(r"[./-]", m[0])) if w]


def _is_ascii_word(word: str) -> bool:
    return (
        word.isascii() and len(word) > 1 and word[0].isalpha() and word.lower() not in _NOT_SKILLS
    )


def skill_terms(rubric: Rubric) -> set[str]:
    """Words written like names: "SQL", "Next.js", a capital inside a sentence, or a single
    word in a list in brackets, such as "(pytest, httpx)"."""
    terms: set[str] = set()
    for c in rubric.criteria:
        first = _WORD_RE.match(c.name)
        if first and c.name.isascii():  # "Python backend"; in Vietnamese it may be any syllable
            terms.update(w for w in _words(first[0]) if _is_ascii_word(w))
        for text in (c.name, c.description):
            for m in _WORD_RE.finditer(text):
                word = m[0]
                before = text[: m.start()].rstrip(" (\"'")
                starts_sentence = not before or before[-1] in ".:!?\n"
                odd = any(ch.isupper() or ch.isdigit() or ch in ".+#" for ch in word[1:])
                if odd or (word[0].isupper() and not starts_sentence):
                    terms.update(w for w in _words(word) if _is_ascii_word(w))
            for inside in re.findall(r"\(([^)]*)\)", text):
                items = [i.strip() for i in inside.split(",")]
                terms.update(i for i in items if _WORD_RE.fullmatch(i) and _is_ascii_word(i))
    return {t.lower() for t in terms}


def requirement_overlap(hidden: str, rubric: Rubric) -> list[str]:
    """Words of the rubric that the hidden text also uses, or nothing if they prove little."""
    text = " ".join(plain_reading(fold_lookalikes(clean_text(hidden))).split())
    words = {w.lower() for w in _words(text)}
    squashed = re.sub(r"\W", "", text).lower()  # words may be glued together in the PDF
    skills = sorted(t for t in skill_terms(rubric) if t in words or (len(t) >= 6 and t in squashed))
    if skills:
        return skills
    prose = " ".join(f"{c.name} {c.description}" for c in rubric.criteria)
    wanted = {strip_accents(w.lower()) for w in _words(prose)}
    plain = sorted(
        w
        for w in words
        if len(w) >= 3 and w not in _NOT_SKILLS and strip_accents(w) in wanted and w.isalpha()
    )
    return plain if len(plain) >= MIN_PLAIN_WORDS else []
