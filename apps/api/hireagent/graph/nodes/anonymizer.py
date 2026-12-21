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


def _sub(regex: re.Pattern[str], kind: str, text: str, counts: Counter[str]) -> str:
    text, n = regex.subn(PLACEHOLDERS[kind], text)
    counts[kind] += n
    return text


def anonymize_text(text: str, parsed: ParsedCV) -> tuple[str, dict[str, int]]:
    counts: Counter[str] = Counter()
    # Order matters: schools before locations ("University of Danang" before "Da Nang").
    text = _sub(URL_RE, "url", text, counts)
    text = _sub(EMAIL_RE, "email", text, counts)
    text = _replace_values(text, [e.school for e in parsed.education if e.school], "school", counts)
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
