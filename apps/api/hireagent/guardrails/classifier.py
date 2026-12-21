"""Layer 2 of the Guard: a local prompt-injection classifier (Prompt Guard 2, 86M).

Default model is the Vietnamese fine-tune of Llama Prompt Guard 2, which needs no
Hugging Face licence approval. Needs the optional `ml` dependency group; without it, or
with GUARD_CLASSIFIER_MODEL empty, the layer is skipped and the Guard uses rules + judge.
"""

import logging
import re
from functools import cache
from typing import Any, Protocol

from hireagent.config import settings
from hireagent.schemas.guard import Signal

log = logging.getLogger(__name__)

_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n\s*[•\-*]\s*|\n{2,}")
MIN_SEGMENT_CHARS = 40
MAX_SEGMENT_CHARS = 600


class Classifier(Protocol):
    def __call__(self, texts: list[str]) -> list[float]:
        """Probability that each text is an injection."""
        ...


def segments(text: str) -> list[str]:
    """Sentence-sized pieces: Prompt Guard works best on short inputs (< 512 tokens)."""
    parts = [" ".join(p.split()) for p in _SPLIT_RE.split(text)]
    merged: list[str] = []
    buf = ""
    for part in parts:
        if not part:
            continue
        buf = f"{buf} {part}".strip() if buf else part
        if len(buf) >= MIN_SEGMENT_CHARS:
            merged.append(buf[:MAX_SEGMENT_CHARS])
            buf = ""
    if buf:
        merged.append(buf[:MAX_SEGMENT_CHARS])
    return merged


class HFClassifier:
    def __init__(self, model_id: str) -> None:
        from transformers import pipeline

        self._pipe: Any = pipeline(
            "text-classification", model=model_id, truncation=True, max_length=512
        )
        id2label: dict[Any, str] = self._pipe.model.config.id2label or {}
        labels = {v.upper() for v in id2label.values()}
        self._positive = "MALICIOUS" if "MALICIOUS" in labels else "INJECTION"

    def __call__(self, texts: list[str]) -> list[float]:
        if not texts:
            return []
        out = self._pipe(texts, top_k=None, batch_size=16)
        probs = []
        for scores in out:
            by_label = {s["label"].upper(): s["score"] for s in scores}
            probs.append(float(by_label.get(self._positive, 0.0)))
        return probs


@cache
def default_classifier() -> Classifier | None:
    model_id = settings.guard_classifier_model
    if not model_id:
        return None
    try:
        return HFClassifier(model_id)
    except ImportError:
        log.warning("transformers not installed: Guard runs without the classifier layer")
        return None


def classify(text: str, classifier: Classifier, threshold: float = 0.5) -> list[Signal]:
    pieces = segments(text)
    return [
        Signal(source="classifier", name="prompt_guard", score=round(p, 4), span=piece)
        for piece, p in zip(pieces, classifier(pieces), strict=True)
        if p >= threshold
    ]
