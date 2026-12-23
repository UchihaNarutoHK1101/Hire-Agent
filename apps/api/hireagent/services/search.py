"""Search candidates by what their CV says: "ai từng làm RAG?".

Indexing: the anonymised CV text is split into short passages, each with an embedding.
Only text that passed the Guard and the Anonymizer gets here (graph node `index`), so a
flagged CV cannot be found and a search cannot match on a name, a school or a gender.

Searching: two rankings of passages, by meaning (pgvector cosine) and by exact name
(Postgres full-text), merged with reciprocal rank fusion. Meaning finds "tìm kiếm ngữ nghĩa"
for "semantic search"; names find "RAG" or "RMAN" where an embedding is only roughly right.
The word ranking uses names only: with every word of the question in it, common words pushed
good answers down (measured in docs/semantic-search.md).
Every result quotes the passage that matched, copied from the CV.
"""

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.orm import Session

from hireagent.db.models import Application, Candidate, CandidateChunk
from hireagent.services.embeddings import Embedder, EmbeddingError

MAX_CHUNK_CHARS = 320
MIN_CHUNK_CHARS = 80
POOL = 40  # passages taken from each ranking before merging
RRF_K = 60  # the usual constant: rank 1 and rank 2 count almost the same
# Cosine similarity under this is unrelated text (measured with bge-m3, docs/semantic-search.md).
MIN_SIMILARITY = 0.45

Mode = Literal["hybrid", "vector", "keyword"]


# A line with only what the Anonymizer left behind: "[EMAIL] · [PHONE] · [LOCATION]".
_REDACTED_LINE_RE = re.compile(r"(\[[A-Z]+\]|[\W_])+")


def chunk_text(text: str) -> list[str]:
    """Consecutive lines packed into passages; a blank line ends a passage once it is long
    enough to stand alone. Passages are verbatim, so they can be quoted and highlighted."""
    chunks: list[str] = []
    buf: list[str] = []

    def size() -> int:
        return sum(len(line) + 1 for line in buf)

    def flush() -> None:
        if buf:
            chunks.append("\n".join(buf))
            buf.clear()

    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            if size() >= MIN_CHUNK_CHARS:
                flush()
            continue
        if "[" in line and _REDACTED_LINE_RE.fullmatch(line):
            continue
        for piece in _split_long(line):
            if buf and size() + len(piece) > MAX_CHUNK_CHARS:
                flush()
            buf.append(piece)
    if buf and chunks and size() < MIN_CHUNK_CHARS // 2:
        chunks[-1] += "\n" + "\n".join(buf)
    else:
        flush()
    return chunks


def _split_long(line: str) -> Iterable[str]:
    while len(line) > MAX_CHUNK_CHARS:
        cut = line.rfind(" ", 1, MAX_CHUNK_CHARS)
        cut = cut if cut > 0 else MAX_CHUNK_CHARS
        yield line[:cut]
        line = line[cut:].strip()
    if line:
        yield line


def index_candidate(
    session: Session, candidate_id: uuid.UUID, anonymized_text: str, embedder: Embedder | None
) -> int:
    """Replace the candidate's passages and the vector of the whole CV. Without an embedder
    the CV is keyword-searchable only."""
    chunks = chunk_text(anonymized_text)
    vectors: list[list[float]] | list[None] = (
        embedder([*chunks, anonymized_text])
        if embedder is not None and chunks
        else [None] * (len(chunks) + 1)
    )
    *vectors, whole = vectors
    session.execute(update(Candidate).where(Candidate.id == candidate_id).values(embedding=whole))
    session.execute(delete(CandidateChunk).where(CandidateChunk.candidate_id == candidate_id))
    session.add_all(
        CandidateChunk(candidate_id=candidate_id, position=i, text=chunk, embedding=vector)
        for i, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
    )
    return len(chunks)


# ---------------------------------------------------------------------------- searching

_WORD_RE = re.compile(r"[\w+#./]*[\w+#]")
# Question words, not topics. "ai" is Vietnamese for "who"; "AI" in capitals is a topic.
_QUESTION_WORDS = """
ai ứng viên người nào từng đã làm có biết kinh nghiệm về với và hoặc cho các những là ở
trong được không tìm cần giỏi việc dùng sử dụng qua một theo bằng
who has have worked with the a an and or in on of for to is are any candidate candidates
experience experienced someone anyone find using used knows know did does built
"""
_STOPWORDS = frozenset(_QUESTION_WORDS.split())


def keywords(query: str) -> list[str]:
    words = [w for w in _WORD_RE.findall(query) if len(w) > 1 or w.isupper()]
    return [w for w in words if w == "AI" or w.lower() not in _STOPWORDS]


def names(query: str) -> list[str]:
    """Words written like a technology or product: RAG, Django, C++, k8s, A/B."""
    return [w for w in keywords(query) if re.search(r"[A-Z0-9+#]", w)]


@dataclass
class Passage:
    text: str
    similarity: float | None = None


@dataclass
class Hit:
    candidate_id: uuid.UUID
    score: float
    passages: list[Passage] = field(default_factory=list)


@dataclass
class SearchResult:
    mode: Mode
    hits: list[Hit]
    problem: str | None = None  # why the search fell back to keywords only


def _in_job(job_id: uuid.UUID | None) -> list[ColumnElement[bool]]:
    if job_id is None:
        return []
    ids = select(Application.candidate_id).where(Application.job_id == job_id)
    return [CandidateChunk.candidate_id.in_(ids)]


type Ranking = list[tuple[CandidateChunk, float]]


def _by_meaning(session: Session, vector: list[float], where: list[Any]) -> Ranking:
    distance = CandidateChunk.embedding.cosine_distance(vector)
    rows = session.execute(
        select(CandidateChunk, (1 - distance).label("similarity"))
        .where(CandidateChunk.embedding.is_not(None), *where)
        .order_by(distance)
        .limit(POOL)
    ).all()
    return [(chunk, float(sim)) for chunk, sim in rows if sim >= MIN_SIMILARITY]


def _by_words(session: Session, words: list[str], where: list[Any]) -> Ranking:
    if not words:
        return []
    # "simple": no stemming, the same rules for Vietnamese and English.
    document = func.to_tsvector("simple", CandidateChunk.text)
    wanted = func.websearch_to_tsquery("simple", " or ".join(f'"{w}"' for w in words))
    rank = func.ts_rank(document, wanted)
    rows = session.execute(
        select(CandidateChunk, rank)
        .where(document.bool_op("@@")(wanted), *where)
        .order_by(rank.desc(), CandidateChunk.id)
        .limit(POOL)
    ).all()
    return [(chunk, float(r)) for chunk, r in rows]


def fuse(rankings: list[list[uuid.UUID]]) -> dict[uuid.UUID, float]:
    """Reciprocal rank fusion: needs only the order, so the two scores need no common scale."""
    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0.0) + 1 / (RRF_K + rank)
    return scores


def search(
    session: Session,
    query: str,
    embedder: Embedder | None,
    *,
    job_id: uuid.UUID | None = None,
    limit: int = 5,
    quotes: int = 2,
    mode: Mode = "hybrid",
) -> SearchResult:
    where = _in_job(job_id)
    problem = None
    meaning: Ranking = []
    if mode != "keyword":
        try:
            if embedder is None:
                raise EmbeddingError("EMBEDDING_MODEL is empty")
            meaning = _by_meaning(session, embedder([query])[0], where)
        except EmbeddingError as exc:
            problem, mode = str(exc), "keyword"
    words: Ranking = []
    if mode != "vector":
        # On its own the word search has to make do with every word.
        terms = keywords(query) if mode == "keyword" else names(query)
        words = _by_words(session, terms, where)

    chunks = {c.id: c for c, _ in [*meaning, *words]}
    similarity = {c.id: round(s, 3) for c, s in meaning}
    fused = fuse([[c.id for c, _ in meaning], [c.id for c, _ in words]])
    hits: dict[uuid.UUID, Hit] = {}
    # Best passage first: a candidate ranks by it, not by how long the CV is.
    for chunk_id, score in sorted(fused.items(), key=lambda kv: -kv[1]):
        chunk = chunks[chunk_id]
        hit = hits.setdefault(chunk.candidate_id, Hit(chunk.candidate_id, score))
        if len(hit.passages) < quotes:
            hit.passages.append(Passage(chunk.text, similarity.get(chunk_id)))
    return SearchResult(mode=mode, hits=list(hits.values())[:limit], problem=problem)
