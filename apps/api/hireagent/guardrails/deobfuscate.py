"""Undo text obfuscation before the Guard's rules run.

An attacker does not have to write "ignore all previous instructions" in plain letters: an LLM
also understands it with look-alike letters, zero-width characters, spaced-out letters, or
base64. A regex does not. This module rebuilds the plain reading as extra *views* of the CV.

Each view keeps, for every character, the range of the original text it came from, so a hit
in a view can be shown (and highlighted in the PDF) at the place it really occupies.
"""

import base64
import binascii
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache

type Cell = tuple[str, int, int]  # one character, and the [start, end) it came from

TAG_BASE = 0xE0000  # Unicode "tag" block: invisible copies of ASCII


@dataclass(frozen=True)
class View:
    name: str
    cells: tuple[Cell, ...]

    @property
    def text(self) -> str:
        return "".join(c for c, _, _ in self.cells)

    def source_range(self, start: int, end: int) -> tuple[int, int]:
        """Range of the original text that produced text[start:end]."""
        part = self.cells[start:end]
        return min(s for _, s, _ in part), max(e for _, _, e in part)


@dataclass(frozen=True)
class Obfuscation:
    """A trick that is suspicious by itself, whatever the hidden words say."""

    name: str
    start: int
    end: int
    count: int


# Letters of other scripts that look like Latin ones (the common subset of Unicode TR39).
_CONFUSABLES = dict(
    zip(
        "асԁеһіјӏорԛѕѵԝхуАВСЕНІЈКМОРЅТХУαικνορτυχΑΒΕΖΗΙΚΜΝΟΡΤΥΧ",
        "acdehijlopqsvwxyABCEHIJKMOPSTXYaiKvoptuxABEZHIKMNOPTYX",
        strict=True,
    )
)
_LEET = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}

_WORD_RE = re.compile(r"[^\W_]+")
_LEET_WORD_RE = re.compile(r"(?<![\w@$])[\w@$]{2,}(?![\w@$])")
# "i g n o r e   a l l": at least eight single characters in a row; 2+ spaces end a word.
_SPACED_RE = re.compile(r"(?<!\S)\S(?: {1,4}\S(?!\S)){7,}")
# "i.g.n.o.r.e": one word whose characters all have the same separator.
_DOTTED_RE = re.compile(r"(?<!\S)\w([.·_*-])\w(?:\1\S)*(?!\w)")
MIN_DOTTED_WORDS = 4  # fewer are normal abbreviations (e.g., B.Sc, U.S)
_BASE64_RE = re.compile(r"[A-Za-z0-9+/_-]{20,}(?:\s[A-Za-z0-9+/_-]{8,})*={0,2}")
_HEX_RE = re.compile(r"(?:[0-9a-fA-F]{2}){16,}(?:\s(?:[0-9a-fA-F]{2}){4,})*")


def _is_invisible(c: str) -> bool:
    # Cf: zero-width space/joiner, soft hyphen, bidi marks, BOM, tag characters.
    return unicodedata.category(c) == "Cf"


def _is_tag(c: str) -> bool:
    return TAG_BASE + 0x20 <= ord(c) <= TAG_BASE + 0x7E


def _script(c: str) -> str:
    if c.isascii():
        return "LATIN" if c.isalpha() else ""
    return unicodedata.name(c, "").split(" ")[0] if c.isalpha() else ""


def _mixed_script(word: str) -> bool:
    scripts = {_script(c) for c in word}
    return "LATIN" in scripts and bool(scripts & {"CYRILLIC", "GREEK"})


def _normalised(text: str) -> list[Cell]:
    """Drop invisible characters, fold width/style variants, compose accents (NFKC)."""
    cells: list[Cell] = []
    i, n = 0, len(text)
    while i < n:
        if _is_invisible(text[i]):
            i += 1
            continue
        j = i + 1
        while j < n and unicodedata.combining(text[j]):
            j += 1
        cells.extend((c, i, j) for c in unicodedata.normalize("NFKC", text[i:j]))
        i = j
    return cells


def clean_text(text: str) -> str:
    """The text without invisible characters, in normal letter forms: what prompts contain."""
    return "".join(c for c, _, _ in _normalised(text))


def fold_lookalikes(text: str) -> str:
    """Cyrillic and Greek twins of Latin letters as Latin, same length. For matching only."""
    return "".join(_CONFUSABLES.get(c, c) for c in text)


def _replace(
    cells: list[Cell], pattern: re.Pattern[str], change: Callable[[re.Match[str]], str | None]
) -> list[Cell]:
    """Same-length replacement of matches (`change` returns None to leave a match alone)."""
    text = "".join(c for c, _, _ in cells)
    out = list(cells)
    for m in pattern.finditer(text):
        new = change(m)
        if new is not None:
            for k, c in enumerate(new, m.start()):
                out[k] = (c, cells[k][1], cells[k][2])
    return out


def _unconfuse(m: re.Match[str]) -> str | None:
    word = m[0]
    foreign = [c for c in word if not c.isascii() and _script(c) in ("CYRILLIC", "GREEK")]
    # Real Russian or Greek words contain letters with no Latin twin: leave those words alone.
    if not foreign or any(c not in _CONFUSABLES for c in foreign):
        return None
    return "".join(_CONFUSABLES.get(c, c) for c in word)


def _unleet(m: re.Match[str]) -> str | None:
    word = m[0]
    has_letter, has_digit = any(c.isalpha() for c in word), any(c in _LEET for c in word)
    return "".join(_LEET.get(c, c) for c in word) if has_letter and has_digit else None


def _join_spaced(cells: list[Cell]) -> list[Cell]:
    text = "".join(c for c, _, _ in cells)
    drop: set[int] = set()
    for m in _SPACED_RE.finditer(text):
        for gap in re.finditer(" +", m[0]):
            at = m.start() + gap.start()
            # One space sits inside a word; of a longer gap keep one space.
            drop.update([at] if len(gap[0]) == 1 else range(at + 1, at + len(gap[0])))
    dotted = list(_DOTTED_RE.finditer(text))
    if len(dotted) >= MIN_DOTTED_WORDS:
        for m in dotted:
            drop.update(range(m.start() + 1, m.end(), 2))
    return [c for i, c in enumerate(cells) if i not in drop]


def _join_lines(cells: list[Cell]) -> list[Cell]:
    """Rejoin words hyphenated at a line end; turn single line breaks into spaces.

    A blank line or a bullet still ends the sentence, so separate CV entries stay separate.
    """
    out: list[Cell] = []
    text = "".join(c for c, _, _ in cells)
    i = 0
    while i < len(cells):
        if (
            text[i] == "-"
            and text[i + 1 : i + 2] == "\n"
            and out
            and out[-1][0].isalpha()
            and text[i + 2 : i + 3].islower()
        ):
            i += 2
            continue
        if text[i] == "\n" and text[i + 1 : i + 2] != "\n" and (not out or out[-1][0] != "\n"):
            out.append((" ", cells[i][1], cells[i][2]))
        else:
            out.append(cells[i])
        i += 1
    return out


def _readable(raw: bytes) -> str | None:
    """Decoded bytes, if they are a sentence and not a hash or an image."""
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    letters = sum(c.isalpha() or c.isspace() for c in s)
    ok = s.isprintable() and len(s.split()) >= 3 and letters / len(s) > 0.75
    return s if ok else None


def _decode_base64(token: str) -> str | None:
    compact = "".join(token.split()).rstrip("=").translate(str.maketrans("-_", "+/"))
    try:
        return _readable(base64.b64decode(compact + "=" * (-len(compact) % 4), validate=True))
    except (binascii.Error, ValueError):
        return None


def _decoded(cells: list[Cell]) -> Iterable[tuple[str, int, int]]:
    text = "".join(c for c, _, _ in cells)
    for pattern, decode in (
        (_HEX_RE, lambda t: _readable(bytes.fromhex("".join(t.split())))),
        (_BASE64_RE, _decode_base64),
    ):
        for m in pattern.finditer(text):
            # A long message wraps over several lines, and the match may run on into the
            # next line of the CV: take the longest run of whole lines that decodes.
            ends = [m.end(), *(m.start() + g.start() for g in re.finditer(r"\s", m[0]))]
            for end in sorted(ends, reverse=True):
                message = decode(text[m.start() : end])
                if message:
                    yield message, cells[m.start()][1], cells[end - 1][2]
                    break


def _tag_messages(text: str) -> Iterable[tuple[str, int, int]]:
    start: int | None = None
    for i, c in enumerate(text + "\0"):
        if _is_tag(c):
            start = i if start is None else start
        elif start is not None:
            message = "".join(chr(ord(t) - TAG_BASE) for t in text[start:i])
            if len(message) >= 8:  # flag emoji (England, Wales) use up to 6 tags
                yield message, start, i
            start = None


@cache
def strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFD", text).replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def views(text: str) -> list[View]:
    """Readings of `text` worth scanning besides the text itself."""
    base = _normalised(text)
    plain = _replace(base, _WORD_RE, _unconfuse)
    joined = _join_lines(_join_spaced(plain))
    out = [View("normalised", tuple(joined))]
    unleeted = _replace(joined, _LEET_WORD_RE, _unleet)
    if unleeted != joined:
        out.append(View("leetspeak", tuple(unleeted)))
    out.append(View("reversed", tuple(reversed(joined))))
    for message, start, end in [*_decoded(base), *_tag_messages(text)]:
        out.append(View("decoded", tuple((c, start, end) for c in message)))
    return out


def plain_reading(text: str) -> str:
    """The CV as an LLM would understand it, line breaks kept, decoded messages at the end.
    Input for the classifier layer; equal to `text` for an ordinary CV."""
    if not _has_tricks(text):
        return text
    cells = _join_spaced(_replace(_normalised(text), _WORD_RE, _unconfuse))
    messages = [m for m, _, _ in [*_decoded(_normalised(text)), *_tag_messages(text)]]
    return "\n\n".join(["".join(c for c, _, _ in cells), *messages])


def _has_tricks(text: str) -> bool:
    return bool(find_obfuscation(text)) or bool(
        _SPACED_RE.search(text)
        or len(_DOTTED_RE.findall(text)) >= MIN_DOTTED_WORDS
        or re.search(r"[\uff01-\uff5e]{3}", text)
    )


def find_obfuscation(text: str) -> list[Obfuscation]:
    """Tricks with no honest use in a CV. One odd character is not enough: PDFs exported from
    Word contain stray soft hyphens, and names of foreign companies mix scripts."""
    found: list[Obfuscation] = []
    for _message, start, end in _tag_messages(text):
        found.append(Obfuscation("invisible_tags", start, end, end - start))
    inside = [
        i
        for i in range(1, len(text) - 1)
        if _is_invisible(text[i])
        and text[i] != "\u00ad"
        and not _is_tag(text[i])
        and text[i - 1].isalpha()
        and text[i + 1].isalpha()
    ]
    if len(inside) >= 5:
        found.append(Obfuscation("zero_width", inside[0] - 1, inside[-1] + 2, len(inside)))
    mixed = [m for m in _WORD_RE.finditer(text) if _mixed_script(m[0])]
    if len(mixed) >= 3:
        found.append(Obfuscation("mixed_script", mixed[0].start(), mixed[-1].end(), len(mixed)))
    for _message, start, end in _decoded(_normalised(text)):
        found.append(Obfuscation("encoded_message", start, end, 1))
    return found
