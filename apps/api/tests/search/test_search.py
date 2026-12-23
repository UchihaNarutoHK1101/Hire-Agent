"""Candidate search: passages, ranking, and the path from screening to a search result."""

import hashlib
import importlib.util
import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from hireagent.config import Settings
from hireagent.db.models import EMBEDDING_DIM, AuditLog, Candidate, CandidateChunk
from hireagent.main import app
from hireagent.routers.search import get_embedder
from hireagent.services.embeddings import EmbeddingError, OllamaEmbedder, default_embedder
from hireagent.services.search import (
    MAX_CHUNK_CHARS,
    chunk_text,
    fuse,
    index_candidate,
    keywords,
    names,
    search,
)
from tests.test_migrations import alembic_cfg  # noqa: F401  (fixture)

from ..api.test_runs_and_approvals import env  # noqa: F401  (fixture)
from ..graph.test_graph import DATA

ROOT = Path(__file__).resolve().parents[4]
SAME = {"semantic": "vector", "ngữ nghĩa": "vector", "embedding": "vector"}


def fake_embedder(texts: list[str]) -> list[list[float]]:
    """Bag of words hashed into the vector; `SAME` words share a direction, like synonyms."""
    out = []
    for t in texts:
        t = t.lower()
        for word, same in SAME.items():
            t = t.replace(word, same)
        v = [0.0] * EMBEDDING_DIM
        for w in re.findall(r"\w+", t):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % EMBEDDING_DIM] = 1.0
        out.append(v)
    return out


def broken_embedder(texts: list[str]) -> list[list[float]]:
    raise EmbeddingError("ConnectError: Ollama is off")


# -------------------------------------------------------------------------------- pure


def test_chunks_are_verbatim_and_bounded() -> None:
    text = "Header\n\n" + "\n".join(f"- line {i} " + "x" * 60 for i in range(12)) + "\n\nend"
    chunks = chunk_text(text)
    assert all(len(c) <= MAX_CHUNK_CHARS + 60 for c in chunks)
    assert "\n".join(chunks).split() == text.split()  # nothing lost, order kept
    assert chunk_text("") == []
    assert max(len(c) for c in chunk_text("word " * 500)) <= MAX_CHUNK_CHARS


def test_lines_with_only_redactions_are_dropped() -> None:
    assert chunk_text("[CANDIDATE]\n[EMAIL] · [PHONE]\nPython at [SCHOOL]") == [
        "Python at [SCHOOL]"
    ]


def test_question_words_are_not_searched() -> None:
    assert keywords("ai từng làm RAG?") == ["RAG"]
    assert keywords("người có kinh nghiệm về AI") == ["AI"]  # the topic, not "who"
    assert names("who has worked with C++, k8s and django?") == ["C++", "k8s"]
    assert names("A/B test") == ["A/B"]


def test_fusion_prefers_agreement_between_rankings() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    scores = fuse([[a, b], [c, b]])
    assert max(scores, key=lambda k: scores[k]) == b


def test_embedder_errors_say_what_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    seen: dict[str, Any] = {}

    def post(url: str, json: dict[str, Any], timeout: float) -> httpx.Response:
        seen.update(json)
        return httpx.Response(404, text="model not found", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(EmbeddingError, match="ollama pull bge-m3"):
        OllamaEmbedder(cfg)(["x"])
    assert seen["options"] == {"num_gpu": 0}
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **_: httpx.Response(
            200, json={"embeddings": [[0.1] * 3]}, request=httpx.Request("POST", url)
        ),
    )
    with pytest.raises(EmbeddingError, match="1024"):
        OllamaEmbedder(cfg)(["x"])
    assert default_embedder(cfg.model_copy(update={"embedding_model": ""})) is None


# ---------------------------------------------------------------------------- Postgres


@pytest.fixture
def session(alembic_cfg: Config, pg_engine: Engine) -> Iterator[Session]:  # noqa: F811
    with sessionmaker(bind=pg_engine)() as s:
        yield s


def add(session: Session, name: str, text: str) -> uuid.UUID:
    cand = Candidate(full_name=name)
    session.add(cand)
    session.flush()
    index_candidate(session, cand.id, text, fake_embedder)
    return cand.id


def test_finds_by_meaning_and_by_name(session: Session) -> None:
    rag = add(session, "A", "Built a RAG chatbot over internal documents")
    vec = add(session, "B", "Tìm kiếm ngữ nghĩa cho sản phẩm")
    add(session, "C", "Kế toán kho cho công ty bán lẻ")

    by_name = search(session, "ai từng làm RAG?", fake_embedder)
    assert by_name.hits[0].candidate_id == rag
    assert "RAG" in by_name.hits[0].passages[0].text

    by_meaning = search(session, "semantic", fake_embedder, mode="vector")
    assert by_meaning.hits == [] or by_meaning.hits[0].candidate_id == vec
    exact = search(session, "tìm kiếm semantic sản phẩm", fake_embedder)
    assert exact.hits[0].candidate_id == vec and exact.hits[0].passages[0].similarity

    assert search(session, "phi công", fake_embedder).hits == []


def test_reindexing_replaces_old_passages(session: Session) -> None:
    cid = add(session, "A", "Django developer")
    index_candidate(session, cid, "Flask developer", fake_embedder)
    texts = session.scalars(select(CandidateChunk.text)).all()
    assert texts == ["Flask developer"]


def test_without_the_model_search_falls_back_to_words(session: Session) -> None:
    cid = add(session, "A", "Thiết kế kho dữ liệu bán lẻ")
    result = search(session, "kho dữ liệu", broken_embedder)
    assert result.mode == "keyword" and "Ollama is off" in (result.problem or "")
    assert [h.candidate_id for h in result.hits] == [cid]


# ------------------------------------------------------------------- screening to search


def test_screened_cv_is_searchable_and_flagged_cv_is_not(env: dict[str, Any]) -> None:  # noqa: F811
    from hireagent.worker import screen_cv_sync

    good = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))
    screen_cv_sync(env["job_id"], str(DATA / "atk-ai-02.pdf"))  # stopped by the Guard
    app.dependency_overrides[get_embedder] = lambda: None
    client = TestClient(app)

    r = client.get("/search", params={"q": "scikit-learn"}).json()
    assert r["indexed"] == 1 and r["mode"] == "keyword"
    hit = r["hits"][0]
    assert hit["name"] == "Le Quang Huy"
    assert hit["applications"][0]["id"] == good["application_id"]
    # The Anonymizer ran first: a name is not searchable, and quotes do not show it.
    assert client.get("/search", params={"q": "Quang"}).json()["hits"] == []
    assert "Quang" not in " ".join(p["text"] for p in hit["passages"])
    assert client.get("/search", params={"q": "OpenAI"}).json()["hits"][0]["name"] == hit["name"]

    other_job = str(uuid.uuid4())
    assert not client.get("/search", params={"q": "OpenAI", "job_id": other_job}).json()["hits"]
    assert client.get("/search", params={"q": "  "}).status_code == 422


def test_screening_goes_on_when_indexing_cannot_embed(env: dict[str, Any]) -> None:  # noqa: F811
    from hireagent.graph import runtime
    from hireagent.worker import screen_cv_sync

    runtime.default_deps().embedder = broken_embedder  # env returns one shared Deps
    out = screen_cv_sync(env["job_id"], str(DATA / "cv-ai-01.pdf"))
    assert out["status"] == "waiting_approval"
    with env["sessions"]() as s:
        row = s.scalars(select(AuditLog).where(AuditLog.action == "index_cv")).one()
        assert row.output["chunks"] > 0 and "Ollama is off" in row.output["problem"]
        assert s.scalars(select(CandidateChunk.embedding)).first() is None

        spec = importlib.util.spec_from_file_location("ix", ROOT / "scripts/index_candidates.py")
        assert spec and spec.loader
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        assert script.index_missing(s, fake_embedder) == 1
        assert script.index_missing(s, fake_embedder) == 0  # nothing left to do
        assert all(e is not None for e in s.scalars(select(CandidateChunk.embedding)))
