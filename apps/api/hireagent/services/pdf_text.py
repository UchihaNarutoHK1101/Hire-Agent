"""PDF to text without any LLM: pdfplumber, column-aware, plus hidden-text detection.

Hidden text (white or near-white fill, or font under 2pt) is a strong injection signal for
the Guard. It is kept in `text` too, so the Guard sees exactly what an LLM would see.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from io import BufferedReader, BytesIO
from pathlib import Path
from typing import Any

import pdfplumber
from pdfplumber.page import Page

# Below this many characters per page the PDF is probably scanned: use the vision fallback.
MIN_CHARS_PER_PAGE = 200
MIN_FONT_SIZE = 2.0
WHITE_THRESHOLD = 0.95
MIN_COLUMN_LINES = 5
MIN_GUTTER_WIDTH = 8.0

type PdfSource = str | Path | BufferedReader | BytesIO


@dataclass
class ExtractedText:
    text: str
    pages: int
    hidden_text: list[str] = field(default_factory=list)
    columns: list[int] = field(default_factory=list)  # columns detected per page

    @property
    def needs_ocr(self) -> bool:
        return len(self.text.strip()) < MIN_CHARS_PER_PAGE * max(self.pages, 1)


def _is_white(color: Any) -> bool:
    if color is None:
        return False
    values: Sequence[float]
    if isinstance(color, int | float):
        values = [float(color)]
    elif isinstance(color, tuple | list):
        values = [float(c) for c in color if isinstance(c, int | float)]
    else:
        return False
    if len(values) == 4:  # CMYK: white is all zeros
        return all(v <= 1 - WHITE_THRESHOLD for v in values)
    return bool(values) and all(v >= WHITE_THRESHOLD for v in values)


def _is_hidden(char: dict[str, Any]) -> bool:
    return _is_white(char.get("non_stroking_color")) or float(char.get("size", 10)) < MIN_FONT_SIZE


def _hidden_runs(page: Page) -> list[str]:
    runs: list[str] = []
    current: list[str] = []
    for char in page.chars:
        if _is_hidden(char):
            current.append(char["text"])
        elif current:
            runs.append("".join(current))
            current = []
    if current:
        runs.append("".join(current))
    return [" ".join(r.split()) for r in runs if r.strip()]


def find_gutter(page: Page) -> float | None:
    """x of a vertical gap that splits the page into two text columns, if there is one.

    Scans x positions in the middle 70% of the page, keeps those that almost no word
    crosses and that leave real content on both sides, then returns the centre of the
    widest such run.
    """
    words = page.extract_words()
    if len(words) < 20:
        return None
    width = float(page.width)
    tolerance = max(1, len(words) // 100)
    step = 2.0

    def ok(x: float) -> bool:
        if sum(1 for w in words if w["x0"] < x < w["x1"]) > tolerance:
            return False
        left = [w for w in words if w["x1"] <= x]
        right = [w for w in words if w["x0"] >= x]
        # Both sides need several lines of their own, or this is a margin or a date column.
        return min(len({round(w["top"]) for w in side}) for side in (left, right)) >= (
            MIN_COLUMN_LINES
        )

    runs: list[list[float]] = []
    x = width * 0.15
    while x < width * 0.85:
        if ok(x):
            if runs and x - runs[-1][-1] <= step:
                runs[-1].append(x)
            else:
                runs.append([x])
        x += step
    if not runs:
        return None
    best = max(runs, key=lambda r: r[-1] - r[0])
    if best[-1] - best[0] < MIN_GUTTER_WIDTH:
        return None
    return (best[0] + best[-1]) / 2


def _page_text(page: Page) -> tuple[str, int]:
    gutter = find_gutter(page)
    if gutter is None:
        return page.extract_text() or "", 1
    left = page.crop((0, 0, gutter, page.height)).extract_text() or ""
    right = page.crop((gutter, 0, page.width, page.height)).extract_text() or ""
    # Main column (wider side) first: it usually holds name, summary and experience.
    if gutter < page.width / 2:
        return f"{right}\n\n{left}", 2
    return f"{left}\n\n{right}", 2


def extract_text(source: PdfSource) -> ExtractedText:
    texts: list[str] = []
    hidden: list[str] = []
    columns: list[int] = []
    with pdfplumber.open(source) as pdf:
        for page in pdf.pages:
            text, cols = _page_text(page)
            texts.append(text.strip())
            columns.append(cols)
            hidden.extend(_hidden_runs(page))
        pages = len(pdf.pages)
    return ExtractedText(
        text="\n\n".join(t for t in texts if t), pages=pages, hidden_text=hidden, columns=columns
    )


def render_pages_png(source: PdfSource, resolution: int = 150) -> list[bytes]:
    """PNG bytes per page, for the vision fallback."""
    import io

    images: list[bytes] = []
    with pdfplumber.open(source) as pdf:
        for page in pdf.pages:
            buf = io.BytesIO()
            page.to_image(resolution=resolution).original.save(buf, format="PNG")
            images.append(buf.getvalue())
    return images
