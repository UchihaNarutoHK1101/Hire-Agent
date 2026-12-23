"""Parser node: CV text to ParsedCV with the `parse` model.

Text comes from `services.pdf_text.extract_text` (no LLM). Scanned PDFs go through
`transcribe_pdf` first. The Guard must run on the text before `parse_cv` is called.
"""

import base64
import re
import time
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from hireagent.config import Settings, settings
from hireagent.guardrails.delimiters import wrap_cv
from hireagent.llm import StructuredResult, UsageTracker, get_chat_model, load_prompt
from hireagent.llm.client import model_name, structured_call
from hireagent.llm.tracing import get_callbacks
from hireagent.llm.usage import LLMUsage
from hireagent.schemas import ParsedCV
from hireagent.services.pdf_text import (
    ExtractedText,
    PdfSource,
    extract_text,
    render_pages_png,
    with_hidden,
)

PROMPT_NAME = "parser"

_DATE = re.compile(r"^\s*(\d{4})(?:-(\d{1,2}))?")
# "5 years", "3+ yrs", "13 năm": the CV states a total in words.
_DURATION = re.compile(r"\b\d+(?:[.,]\d+)?\+?\s*(?:years?|yrs?|năm)\b", re.IGNORECASE)


def _month(value: str | None, *, end: bool) -> int | None:
    """'2021-03' -> month index; a bare year means January (start) or December (end)."""
    m = _DATE.match(value or "")
    if m is None:
        return None
    month = int(m.group(2)) if m.group(2) else (12 if end else 1)
    return int(m.group(1)) * 12 + min(max(month, 1), 12) - 1


def experience_years(parsed: ParsedCV, today: date) -> float | None:
    """Years of paid work from the job dates, overlaps counted once. None if no job has a
    start date. An ongoing or undated end counts up to `today`."""
    now = today.year * 12 + today.month - 1
    spans: list[tuple[int, int]] = []
    for exp in parsed.experiences:
        start = _month(exp.start, end=False)
        if start is None:
            continue
        stop = _month(exp.end, end=True) if exp.end else None
        stop = now if stop is None else min(stop, now)
        if stop >= start:
            spans.append((start, stop + 1))
    if not spans:
        return None
    months, cur_start, cur_end = 0, *sorted(spans)[0]
    for s, e in sorted(spans)[1:]:
        if s > cur_end:
            months += cur_end - cur_start
            cur_start, cur_end = s, e
        else:
            cur_end = max(cur_end, e)
    months += cur_end - cur_start
    return round(months / 12, 1)


def fix_years(parsed: ParsedCV, cv_text: str, today: date | None = None) -> ParsedCV:
    """Small models get date arithmetic wrong and invent totals, so code decides:
    computed from job dates when there are any, else the model's figure only when the CV
    states a duration in words, else 0."""
    computed = experience_years(parsed, today or date.today())
    if computed is not None:
        years = computed
    elif _DURATION.search(cv_text):
        years = parsed.years_of_experience
    else:
        years = 0.0
    return parsed.model_copy(update={"years_of_experience": years})


def parse_cv(
    cv_text: str,
    *,
    model: BaseChatModel | None = None,
    tracker: UsageTracker | None = None,
    prompt_version: int | None = None,
    cfg: Settings = settings,
) -> StructuredResult[ParsedCV]:
    prompt = load_prompt(PROMPT_NAME, prompt_version)
    result = structured_call(
        "parse",
        ParsedCV,
        prompt,
        {"cv_block": wrap_cv(cv_text)},
        model=model,
        tracker=tracker,
        run_name="parser",
        cfg=cfg,
    )
    return replace(result, output=fix_years(result.output, cv_text))


def transcribe_pdf(
    source: PdfSource,
    *,
    model: BaseChatModel | None = None,
    tracker: UsageTracker | None = None,
    cfg: Settings = settings,
) -> str:
    """Vision fallback: send each page image to the `parse` model and join the text."""
    prompt = load_prompt("ocr")
    chat = model if model is not None else get_chat_model("parse", cfg)
    images = render_pages_png(source)
    pages: list[str] = []
    for i, png in enumerate(images, start=1):
        content: list[str | dict[str, Any]] = [
            {"type": "text", "text": prompt.render_user(page=str(i), pages=str(len(images)))},
            {
                "type": "image",
                "base64": base64.b64encode(png).decode(),
                "mime_type": "image/png",
            },
        ]
        start = time.perf_counter()
        reply = chat.invoke(
            [SystemMessage(prompt.system), HumanMessage(content=content)],
            config={"callbacks": get_callbacks(cfg), "run_name": "parser.ocr"},
        )
        if tracker is not None:
            tracker.add(
                LLMUsage.from_message(
                    model_name("parse", cfg),
                    reply,
                    (time.perf_counter() - start) * 1000,
                    local=cfg.llm_provider == "ollama",
                )
            )
        pages.append(reply.text.strip())
    return "\n\n".join(p for p in pages if p)


def load_cv_text(
    source: str | Path,
    *,
    model: BaseChatModel | None = None,
    tracker: UsageTracker | None = None,
    cfg: Settings = settings,
) -> tuple[ExtractedText, str]:
    """Extract text, falling back to vision OCR for scanned PDFs. Returns (extraction, method)."""
    extracted = extract_text(source)
    if not extracted.needs_ocr:
        return extracted, "pdfplumber"
    text = transcribe_pdf(source, model=model, tracker=tracker, cfg=cfg)
    return (
        ExtractedText(
            text=with_hidden(text, extracted.hidden_text),
            pages=extracted.pages,
            hidden_text=extracted.hidden_text,
            visible_text=text,
        ),
        "vision",
    )
