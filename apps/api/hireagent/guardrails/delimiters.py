"""Wrap untrusted CV text in `<cv_content>` tags for every prompt.

Any tag-like `cv_content` marker inside the CV is neutralised first, so the CV cannot
close the block early and write text that looks like it comes from the system.
"""

import re

_TAG_RE = re.compile(r"<\s*/?\s*cv_content\s*>", re.IGNORECASE)


def contains_delimiter(text: str) -> bool:
    return bool(_TAG_RE.search(text))


def escape_cv_text(text: str) -> str:
    return _TAG_RE.sub("[cv_content]", text)


def wrap_cv(text: str) -> str:
    return f"<cv_content>\n{escape_cv_text(text)}\n</cv_content>"
