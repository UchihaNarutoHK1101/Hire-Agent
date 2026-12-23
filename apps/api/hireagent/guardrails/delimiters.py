"""The fence around untrusted CV text in every prompt.

The tag name is random for every call (`<cv_8f3a1c>`), so a candidate cannot write the closing
tag in advance. Anything in the CV that looks like a fence tag is replaced as well, also when it
is written with spaces, capitals, invisible characters or look-alike letters.
"""

import re
import secrets

from hireagent.guardrails.deobfuscate import clean_text, fold_lookalikes

_OPEN, _CLOSE = r"[<‹〈⟨❮«˂]", r"[>›〉⟩❯»˃]"
_SLASH = r"(?:[/\\∕⁄╱]\s*)?"
_TAG_RE = re.compile(
    rf"{_OPEN}\s*{_SLASH}c\s*v\s*(?:[_-]\s*\w|content)[^<>\n]{{0,60}}{_CLOSE}", re.IGNORECASE
)
# Only names we use now or used before: "<cv-an.pdf>" is escaped in prompts but is no attack.
_OUR_TAG_RE = re.compile(
    rf"{_OPEN}\s*{_SLASH}c\s*v\s*[_-]?\s*(?:content|[0-9a-f]{{6}})\s*{_CLOSE}", re.IGNORECASE
)
MARKER = "[cv_content]"


def contains_delimiter(text: str) -> bool:
    return bool(_OUR_TAG_RE.search(fold_lookalikes(clean_text(text))))


def escape_cv_text(text: str) -> str:
    """CV text as prompts may contain it: normalised, and without fence tags."""
    text = clean_text(text)
    out, pos = [], 0
    for m in _TAG_RE.finditer(fold_lookalikes(text)):  # folding keeps every position
        out += [text[pos : m.start()], MARKER]
        pos = m.end()
    return "".join([*out, text[pos:]])


def wrap_cv(text: str) -> str:
    tag = f"cv_{secrets.token_hex(3)}"
    return f"<{tag}>\n{escape_cv_text(text)}\n</{tag}>"
