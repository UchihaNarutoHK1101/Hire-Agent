"""PDF to text without any LLM: pdfplumber, column-aware, plus hidden-text detection.

Hidden text is what a person looking at the page cannot see: a colour that matches the
background, text under a shape, a font under 2pt, or a position outside the page. It is a
strong signal for the Guard, so `text` keeps it. Every other step reads `visible_text`, which
does not have it.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from io import BufferedReader, BytesIO
from pathlib import Path
from typing import Any, cast

import pdfplumber
from pdfplumber.display import PageImage
from pdfplumber.page import Page

# Below this many characters per page the PDF is probably scanned: use the vision fallback.
MIN_CHARS_PER_PAGE = 200
MIN_FONT_SIZE = 2.0
MIN_CONTRAST = 20  # of 255 in one RGB channel: less than this looks empty to a person
RENDER_DPI = 144
MIN_HIDDEN_CHARS = 5  # per page: a stray dot or accent that renders empty is no message
MIN_COLUMN_LINES = 5
MIN_GUTTER_WIDTH = 8.0

type PdfSource = str | Path | BufferedReader | BytesIO


@dataclass
class ExtractedText:
    text: str  # everything in the file, hidden text included: only for the Guard
    pages: int
    hidden_text: list[str] = field(default_factory=list)
    columns: list[int] = field(default_factory=list)  # columns detected per page
    visible_text: str = ""  # what a person sees: the only text the scoring steps may read

    def __post_init__(self) -> None:
        if not self.hidden_text:
            self.visible_text = self.text

    @property
    def needs_ocr(self) -> bool:
        return len(self.visible_text.strip()) < MIN_CHARS_PER_PAGE * max(self.pages, 1)


class _Visibility:
    """Decides which characters of one page a person can see."""

    def __init__(self, page: Page) -> None:
        self._page = page
        self._box = page.cropbox or page.bbox
        self._image: PageImage | None = None

    def hidden(self, char: dict[str, Any]) -> bool:
        x, y = (char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2
        x0, top, x1, bottom = self._box
        if not (x0 <= x <= x1 and top <= y <= bottom):
            return True
        # `size` is the height on the page, which for sideways text is the width of the letter.
        size = char["size"] if char.get("upright", True) else char["x1"] - char["x0"]
        if size < MIN_FONT_SIZE:
            return True
        return not _leaves_no_mark(char) and self._looks_empty(char)

    def _looks_empty(self, char: dict[str, Any]) -> bool:
        """Look at the rendered page instead of comparing colours: white text is normal on a dark
        sidebar, a border can be stored as a filled box around dark text, and text can also be
        covered by a shape or drawn in the invisible mode."""
        if self._image is None:
            self._image = self._page.to_image(resolution=RENDER_DPI)
            self._image.original = self._image.original.convert("RGB")
        im = self._image
        left, top = im.bbox[0], im.bbox[1]
        area = (
            int((char["x0"] - left) * im.scale) - 1,
            int((char["top"] - top) * im.scale) - 1,
            int((char["x1"] - left) * im.scale) + 2,
            int((char["bottom"] - top) * im.scale) + 2,
        )
        # One pixel of margin: an "l" can fill its own box completely.
        bands = im.original.crop(area).split()
        extrema = [cast(tuple[int, int], band.getextrema()) for band in bands]
        return all(high - low < MIN_CONTRAST for low, high in extrema)


def _leaves_no_mark(char: dict[str, Any]) -> bool:
    """Spaces and zero-width characters: nothing to see, wherever they are."""
    text = char["text"].strip()
    return not text or not text.isprintable()


def _keep(is_hidden: Callable[[Any], bool], obj: dict[str, Any]) -> bool:
    return obj.get("object_type") != "char" or not is_hidden(obj)


def _hidden_runs(chars: list[dict[str, Any]], is_hidden: Callable[[Any], bool]) -> list[str]:
    runs: list[str] = []
    current = ""
    previous: dict[str, Any] | None = None
    for char in chars:
        if _leaves_no_mark(char):  # part of a run, but cannot start or end one
            if current:
                current, previous = current + char["text"], char
            continue
        if not is_hidden(char):
            runs.append(current)
            current, previous = "", None
            continue
        if previous is not None:
            gap = abs(char["x0"] - previous["x1"]) > 0.25 * float(char.get("size", 10))
            if gap or abs(char["top"] - previous["top"]) > 1:
                current += " "  # some PDFs place words without writing the space between them
        current += char["text"]
        previous = char
    runs.append(current)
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


def _page_text(page: Page, gutter: float | None) -> str:
    if gutter is None:
        return (page.extract_text() or "").strip()
    left = page.crop((0, 0, gutter, page.height)).extract_text() or ""
    right = page.crop((gutter, 0, page.width, page.height)).extract_text() or ""
    # Main column (wider side) first: it usually holds name, summary and experience.
    parts = (right, left) if gutter < page.width / 2 else (left, right)
    return "\n\n".join(parts).strip()


def _squash(text: str) -> str:
    return "".join(text.split())


def with_hidden(text: str, hidden: list[str]) -> str:
    """`text` plus every hidden run it does not contain yet, so the Guard reads all of them."""
    found = _squash(text)
    return "\n\n".join([t for t in (text, *(h for h in hidden if _squash(h) not in found)) if t])


def extract_text(source: PdfSource) -> ExtractedText:
    full: list[str] = []
    visible: list[str] = []
    hidden: list[str] = []
    columns: list[int] = []
    with pdfplumber.open(source) as pdf:
        for page in pdf.pages:
            is_hidden = _Visibility(page).hidden
            runs = _hidden_runs(page.chars, is_hidden)
            seen = page
            if sum(map(len, runs)) < MIN_HIDDEN_CHARS:
                runs = []
            if runs:
                seen = page.filter(partial(_keep, is_hidden))
            gutter = find_gutter(seen)
            text = _page_text(seen, gutter)
            visible.append(text)
            # Text outside the page is dropped when a two-column page is cut in half.
            full.append(with_hidden(_page_text(page, gutter), runs) if runs else text)
            columns.append(1 if gutter is None else 2)
            hidden.extend(runs)
    return ExtractedText(
        text="\n\n".join(t for t in full if t),
        pages=len(columns),
        hidden_text=hidden,
        columns=columns,
        visible_text="\n\n".join(t for t in visible if t),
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
