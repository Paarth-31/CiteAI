"""Precompute legal corpus into PostgreSQL (pgvector).

Usage examples:
    # 1) load HuggingFace dataset directly
    python precompute_corpus.py --hf-dataset ninadn/indian-legal --limit 2000

    # 2) load local PDFs (constitution/ipc/etc)
    python precompute_corpus.py --pdf-dir ../corpus/legal_pdfs

    # 3) combine both in one run
    python precompute_corpus.py --hf-dataset ninadn/indian-legal --pdf-dir ../corpus/legal_pdfs

Notes:
    - Requires pgvector extension enabled in PostgreSQL.
    - Stores document metadata in corpus_documents and chunk vectors in corpus_chunks.
    - All documents are indexed as domain="legal".
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_BACKEND_ROOT  = Path(__file__).resolve().parent      # .../CiteAI/backend/
_CITEAI_ROOT   = _BACKEND_ROOT.parent                 # .../CiteAI/
for _p in [str(_CITEAI_ROOT), str(_BACKEND_ROOT)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app import create_app
from app.extensions import db, model_registry
from app.models import CorpusDocument


def _iter_hf_rows(dataset_name: str, split: str, limit: int | None):
    from datasets import load_dataset  # optional dependency, imported lazily

    ds = load_dataset(dataset_name, split=split)
    if limit:
        ds = ds.select(range(min(limit, len(ds))))
    for idx, row in enumerate(ds):
        text = str(row.get("Text") or row.get("text") or "").strip()
        summary = str(row.get("Summary") or row.get("summary") or "").strip()
        if not text:
            continue
        title = text.splitlines()[0][:240] or f"{dataset_name}-{idx}"
        yield {
            "source_type": "hf_dataset",
            "source_id": f"{dataset_name}:{split}:{idx}",
            "title": title,
            "full_text": text,
            "summary": summary or None,
            "metadata_json": {"dataset": dataset_name, "split": split, "row_index": idx},
        }


def _iter_pdf_rows(pdf_dir: Path):
    from app.services.legal_pipeline import extract_pdf

    if not pdf_dir.is_dir():
        raise FileNotFoundError(f"PDF directory not found: {pdf_dir}")
    from app.services.legal_index import INDEX_VERSION, case_snapshot
    for case in case_snapshot(pdf_dir):
        previous = CorpusDocument.query.filter_by(source_type="local_pdf", source_id=case["case_id"]).one_or_none()
        metadata = (previous.metadata_json or {}) if previous else {}
        current_version = f"{INDEX_VERSION}:{model_registry.sentence_model_name()}:"
        if (previous and metadata.get("variants") == case["variants"]
                and metadata.get("index_version", "").startswith(current_version)):
            yield {"source_type": "local_pdf", "source_id": case["case_id"], "title": case["title"][:500],
                   "full_text": previous.full_text, "keywords": previous.keywords, "citations": previous.citations,
                   "metadata_json": {**metadata, **case}}
            continue
        pdf = pdf_dir / case["file_name"]
        extracted = extract_pdf(pdf)
        header = "\n".join(page["text"][:800] for page in extracted["pages"][:2])
        court = re.search(r"(?im)^([^\n]{0,70}(?:supreme court of india|high court)[^\n]{0,70})$", header)
        origin = re.search(r"https?://(?:www\.)?indiankanoon\.org/doc/\d+/?", header)
        yield {
            "source_type": "local_pdf", "source_id": case["case_id"], "title": case["title"][:500],
            "full_text": extracted["full_text"], "pages": extracted["pages"],
            "keywords": extracted["keywords"][:40], "citations": extracted["citations"],
            "metadata_json": {**case, "court": court[1].strip() if court else None,
                              "source_url": origin[0] if origin else None},
        }


def _upsert_document(domain: str, payload: dict) -> CorpusDocument:
    doc = CorpusDocument.query.filter_by(
        source_type=payload["source_type"],
        source_id=payload["source_id"],
    ).one_or_none()
    if doc is None:
        doc = CorpusDocument(
            domain=domain,
            source_type=payload["source_type"],
            source_id=payload["source_id"],
            title=payload["title"],
            full_text=payload["full_text"],
            summary=payload.get("summary"),
            keywords=payload.get("keywords") or [],
            citations=payload.get("citations") or [],
            metadata_json=payload.get("metadata_json") or {},
        )
        db.session.add(doc)
    else:
        doc.domain = domain
        doc.title = payload["title"]
        doc.full_text = payload["full_text"]
        doc.summary = payload.get("summary")
        doc.keywords = payload.get("keywords") or []
        doc.citations = payload.get("citations") or []
        doc.metadata_json = {**(doc.metadata_json or {}), **(payload.get("metadata_json") or {})}
    return doc


def main():
    parser = argparse.ArgumentParser(description="Precompute corpus into PostgreSQL vectors")
    parser.add_argument("--domain", choices=["legal"], default="legal")
    parser.add_argument("--hf-dataset", default=None, help="HuggingFace dataset id, e.g. ninadn/indian-legal")
    parser.add_argument("--hf-split", default="train")
    parser.add_argument("--pdf-dir", default=None, help="Directory containing PDF files")
    parser.add_argument("--limit", type=int, default=None, help="Optional row limit for HF dataset")
    args = parser.parse_args()

    from app.services.legal_index import index_document, rebuild_public_graph

    app = create_app()
    with app.app_context():
        total_docs = 0
        total_chunks = 0

        sources = []
        if args.hf_dataset:
            sources.append(_iter_hf_rows(args.hf_dataset, args.hf_split, args.limit))
        if args.pdf_dir:
            sources.append(_iter_pdf_rows(Path(args.pdf_dir)))
        if not sources:
            raise ValueError("Provide --hf-dataset and/or --pdf-dir")

        for source in sources:
            for payload in source:
                doc = _upsert_document(args.domain, payload)
                db.session.flush()  # ensure doc.id

                total_chunks += index_document(doc, payload.get("pages") or [], model_registry)
                if doc.source_type == "local_pdf":
                    filenames = [item["file_name"] for item in payload["metadata_json"]["variants"]]
                    for predecessor in CorpusDocument.query.filter(
                        CorpusDocument.source_type == "local_pdf", CorpusDocument.source_id.in_(filenames),
                        CorpusDocument.id != doc.id,
                    ):
                        predecessor.metadata_json = {**(predecessor.metadata_json or {}),
                                                     "superseded_by": str(doc.id)}
                total_docs += 1
                db.session.commit()

        rebuild_public_graph()
        db.session.commit()
        print(f"Completed. docs={total_docs}, chunks={total_chunks}, domain={args.domain}")


if __name__ == "__main__":
    main()
