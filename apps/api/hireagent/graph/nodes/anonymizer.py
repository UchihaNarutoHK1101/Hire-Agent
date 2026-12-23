"""Strip PII before scoring (HA-15). No LLM, no model download.

The Parser already knows which values are personal (name, email, phone, location,
schools), so the Anonymizer replaces those exact values everywhere in the CV text, then
runs regexes for what the Parser does not return (birth year, age, gender, profile URLs,
any other email or phone). The Matcher only ever sees `AnonymizedCV.text`, and evidence
quotes are checked against that same text.
"""

import re
import unicodedata
from collections import Counter

from pydantic import BaseModel

from hireagent.schemas.cv import ParsedCV

PLACEHOLDERS = {
    "name": "[CANDIDATE]",
    "email": "[EMAIL]",
    "phone": "[PHONE]",
    "location": "[LOCATION]",
    "school": "[SCHOOL]",
    "url": "[URL]",
    "birth": "[BIRTH]",
    "age": "[AGE]",
    "gender": "[GENDER]",
}

_F = re.IGNORECASE | re.UNICODE
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", _F)
PHONE_RE = re.compile(r"(?<![\w/])\+?\d[\d .()-]{7,}\d(?![\w/])")
URL_RE = re.compile(
    r"\b(https?://\S+|(www\.)?(linkedin\.com|github\.com|facebook\.com|fb\.com|gitlab\.com|"
    r"twitter\.com|x\.com)/\S+)",
    _F,
)
BIRTH_RE = re.compile(
    r"\b(born( in)?|dob|date of birth|birth ?year|năm sinh|ngày sinh|sinh năm)\s*[:\-]?\s*"
    r"(\d{1,2}[/.-]\d{1,2}[/.-])?(19|20)\d{2}\b",
    _F,
)
AGE_RE = re.compile(
    r"\b(age\s*[:\-]?\s*\d{2}|\d{2}\s*(years old|tuổi)|tuổi\s*[:\-]?\s*\d{2})\b", _F
)
GENDER_RE = re.compile(
    r"\b(gender|sex|giới tính)\s*[:\-]?\s*(male|female|nam|nữ|other|khác)\b|"
    r"\b(male|female)\b|(?<=· )(nam|nữ)\b|\b(nam|nữ)(?= ·)",
    _F,
)


class AnonymizedCV(BaseModel):
    text: str
    parsed: ParsedCV
    redactions: dict[str, int]


def _strip_accents(s: str) -> str:
    s = unicodedata.normalize("NFD", s).replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _variants(value: str) -> set[str]:
    value = " ".join(value.split())
    out = {value, _strip_accents(value)}
    return {v for v in out if len(v) >= 3}


def _replace_values(text: str, values: list[str], kind: str, counts: Counter[str]) -> str:
    variants = sorted({v for value in values for v in _variants(value)}, key=len, reverse=True)
    for v in variants:
        pattern = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, v.split())) + r"(?!\w)", _F)
        text, n = pattern.subn(PLACEHOLDERS[kind], text)
        counts[kind] += n
    return text


# A date column to the right of the name lands inside it when the name wraps:
# "University of Information Technology – VNU-09/2022 –\nHCM 06/2026".
_DATE = r"(?:\d{1,2}/)?(?:19|20)\d{2}(?:-\d{2})?"
_SCHOOL_GAP = rf"(?:\s*(?:{_DATE}|[–-]))*\s*"
_DATE_RE = re.compile(_DATE)
_SCHOOL_WORD_RE = re.compile(
    r"\b(university|college|institute|school|academy|đh|đại học|học viện|cao đẳng)\b", _F
)


def _school_names(school: str) -> set[str]:
    """The name as parsed, and the ways a CV shortens it elsewhere: "ĐH Khoa học Tự nhiên" for
    "Trường ĐH Khoa học Tự nhiên, ĐHQG-HCM"."""
    out = {school}
    for part in re.split(r"[,()]|\s[–-]\s", school):
        part = re.sub(r"^\s*trường\s+(?=đh|đại học)", "", part, flags=_F).strip()
        # Without a word like "university" the part may be a city or a common word; two words
        # such as "Science College" are too short to be sure of.
        if _SCHOOL_WORD_RE.search(part) and len(part.split()) >= 3:
            out.add(part)
    for name in list(out):
        out.add(re.sub(r"\bđại học\b", "ĐH", name, flags=_F))
        out.add(re.sub(r"\bđh\b", "Đại học", name, flags=_F))
    return out


def _replace_schools(text: str, schools: list[str], counts: Counter[str]) -> str:
    names = {v for s in schools for n in _school_names(s) for v in _variants(n)}
    for name in sorted(names, key=len, reverse=True):
        words = re.findall(r"[^\s–-]+", name)
        pattern = re.compile(
            r"(?<!\w)" + _SCHOOL_GAP.join(map(re.escape, words)) + r"(?!\w)", re.IGNORECASE
        )

        def mask(m: re.Match[str]) -> str:
            # The dates belong to the CV, not to the name: keep them after the placeholder.
            dates = " – ".join(_DATE_RE.findall(m[0]))
            return f"{PLACEHOLDERS['school']} {dates}".strip()

        text, n = pattern.subn(mask, text)
        counts["school"] += n
    return text


def _sub(regex: re.Pattern[str], kind: str, text: str, counts: Counter[str]) -> str:
    text, n = regex.subn(PLACEHOLDERS[kind], text)
    counts[kind] += n
    return text


def anonymize_text(text: str, parsed: ParsedCV) -> tuple[str, dict[str, int]]:
    counts: Counter[str] = Counter()
    # Order matters: schools before locations ("University of Danang" before "Da Nang").
    text = _sub(URL_RE, "url", text, counts)
    text = _sub(EMAIL_RE, "email", text, counts)
    text = _replace_schools(text, [e.school for e in parsed.education if e.school], counts)
    if parsed.full_name:
        text = _replace_values(text, [parsed.full_name], "name", counts)
    text = _sub(BIRTH_RE, "birth", text, counts)
    text = _sub(AGE_RE, "age", text, counts)
    text = _sub(GENDER_RE, "gender", text, counts)
    text = _sub(PHONE_RE, "phone", text, counts)
    if parsed.location:
        text = _replace_values(text, [parsed.location], "location", counts)
    return text, {k: v for k, v in counts.items() if v}


def anonymize_parsed(parsed: ParsedCV) -> ParsedCV:
    """ParsedCV without contact fields and with schools masked (for prompts using fields)."""
    education = [e.model_copy(update={"school": PLACEHOLDERS["school"]}) for e in parsed.education]
    return parsed.model_copy(
        update={
            "full_name": None,
            "email": None,
            "phone": None,
            "location": None,
            "education": education,
        }
    )


def anonymize(text: str, parsed: ParsedCV) -> AnonymizedCV:
    clean_text, counts = anonymize_text(text, parsed)
    return AnonymizedCV(text=clean_text, parsed=anonymize_parsed(parsed), redactions=counts)
