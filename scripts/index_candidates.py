"""Index candidates for search and for finding similar CVs: those screened before the features
existed, or while the embedding model was off.

    uv run --package hireagent-api python scripts/index_candidates.py [--all]

Only candidates with a parsed CV are indexed: they passed the Guard (or a reviewer cleared
them), and the Anonymizer needs the parsed fields.
"""

from __future__ import annotations

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from hireagent.db.models import Candidate, CandidateChunk
from hireagent.graph.nodes.anonymizer import anonymize
from hireagent.schemas import ParsedCV
from hireagent.services.embeddings import Embedder, default_embedder
from hireagent.services.pdf_text import extract_text
from hireagent.services.search import index_candidate
from hireagent.worker import candidate_file


def readable_text(cand: Candidate) -> str:
    """raw_text also holds hidden text (HA-36), which must not become searchable."""
    raw = cand.raw_text or ""
    try:
        extracted = extract_text(candidate_file(cand.raw_file_url))
    except (LookupError, OSError):
        return raw  # the file is gone: nothing better to index
    if not extracted.needs_ocr:
        return extracted.visible_text
    for hidden in extracted.hidden_text:  # scanned CV: raw_text is the OCR result
        raw = raw.replace(hidden, "")
    return raw


def index_missing(session: Session, embedder: Embedder | None, everyone: bool = False) -> int:
    q = select(Candidate).where(Candidate.parsed.is_not(None), Candidate.raw_text.is_not(None))
    if not everyone:
        done = select(CandidateChunk.id).where(
            CandidateChunk.candidate_id == Candidate.id, CandidateChunk.embedding.is_not(None)
        )
        missing = ~done.exists()
        if embedder is not None:  # without one, indexing again would only drop vectors
            missing = missing | Candidate.embedding.is_(None)
        q = q.where(missing)
    candidates = session.scalars(q).all()
    for cand in candidates:
        text = anonymize(readable_text(cand), ParsedCV.model_validate(cand.parsed)).text
        index_candidate(session, cand.id, text, embedder)
        session.commit()
    return len(candidates)


def main() -> None:
    from hireagent.db.session import SessionLocal

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--all", action="store_true", help="index again even if already indexed")
    args = ap.parse_args()
    with SessionLocal() as session:
        print(f"indexed {index_missing(session, default_embedder(), args.all)} candidates")


if __name__ == "__main__":
    main()
