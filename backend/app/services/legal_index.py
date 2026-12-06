"""Stable passages, case aliases, and evidence-backed legal relationships."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

from ..extensions import db
from ..models import CorpusChunk, CorpusDocument

INDEX_VERSION = 1
_CITATION = re.compile(r"\bAIR\s*(?:19|20)\d{2}\s*[A-Z]{2,8}\s*\d+|"
                       r"\((?:19|20)\d{2}\)\s*\d+\s*(?:SCC|SCR)\s*\d+", re.I)
_PROVISION = re.compile(
    r"\b(article|section)\s+(\d{1,3}[a-z]?(?:\(\d+\))?)"
    r"(?:\s+of\s+(?:the\s+)?(Constitution(?: of India)?|Indian Penal Code|Evidence Act|"
    r"Code of Criminal Procedure|IPC|CrPC))?", re.I,
)
_INTERPRETS = re.compile(r"\b(?:interpretation|construe[sd]?|scope and ambit|must be read)\b", re.I)
_PARAGRAPH = re.compile(r"\n\s*\n|\n(?=\s{0,12}\d{1,3}[.)]\s+[A-Z])")
_WORD = re.compile(r"\S+")


def legal_key(value: str) -> str:
    value = re.sub(r"\b(?:vs\.?|versus)\s+", "v ", value.casefold())
    return " ".join(re.findall(r"[a-z]+|\d+", value))


def case_snapshot(pdf_dir: Path) -> list[dict]:
    groups: dict[str, list[Path]] = defaultdict(list)
    for path in sorted(pdf_dir.iterdir()):
        if path.is_file() and path.suffix.casefold() == ".pdf":
            key = "-".join(legal_key(path.stem).split())
            key = key.replace("sharad-birdhi-chand-sarda", "sharad-birdhichand-sarda")
            groups[key].append(path)
    rows = []
    for case_id, paths in groups.items():
        preferred = next((p for p in paths if "Birdhichand" in p.name), paths[0])
        caption = preferred.stem.replace("_", " ")
        dated = re.fullmatch(r"(.+) on (\d{1,2} [A-Za-z]+ \d{4})", caption, re.I)
        title, date = dated.groups() if dated else (caption, None)
        rows.append({"case_id": case_id, "title": title, "file_name": preferred.name,
                     "date_label": date, "decision_year": int(date[-4:]) if date else None,
                     "kind": "judgment" if date else "reference",
                     "reuse_status": "unverified",
                     "variants": [{"file_name": p.name, "sha256": sha256(p.read_bytes()).hexdigest()} for p in paths]})
    return rows


def page_passages(pages: list[dict], full_text: str) -> list[dict]:
    passages = []
    for page in pages or [{"page": None, "text": full_text}]:
        content = page.get("text") or ""
        boundaries = [0, *(match.end() for match in _PARAGRAPH.finditer(content)), len(content)]
        for paragraph, (start, end) in enumerate(zip(boundaries, boundaries[1:]), 1):
            words = list(_WORD.finditer(content, start, end))
            offset = 0
            while offset < len(words):
                stop = min(offset + 150, len(words))
                if stop < len(words):
                    stop = next((i for i in range(stop, offset + 100, -1)
                                 if words[i - 1].group().endswith((".", "?", "!"))), stop)
                first, last = words[offset].start(), words[stop - 1].end()
                passages.append({"page": page.get("page"), "paragraph": paragraph,
                                 "start_char": first, "end_char": last, "text": content[first:last]})
                if stop == len(words):
                    break
                offset = stop - 24
    return passages


def index_document(document: CorpusDocument, pages: list[dict], registry) -> int:
    metadata = document.metadata_json or {}
    model = registry.sentence_model_name()
    content_hash = sha256(document.full_text.encode()).hexdigest()
    version = f"{INDEX_VERSION}:{model}:{content_hash}"
    if metadata.get("index_version") == version:
        return CorpusChunk.query.filter_by(corpus_document_id=document.id).count()
    passages = page_passages(pages, document.full_text)
    if not passages:
        raise ValueError("The document has no usable passages.")
    vectors = registry.get_sentence_model().encode([p["text"] for p in passages], convert_to_numpy=True)
    CorpusChunk.query.filter_by(corpus_document_id=document.id).delete(synchronize_session=False)
    source = f"{document.source_type}:{document.source_id}:{version}"
    for index, (piece, vector) in enumerate(zip(passages, vectors, strict=True)):
        anchor = f"{source}:{piece['page']}:{piece['start_char']}"
        db.session.add(CorpusChunk(
            id=uuid5(NAMESPACE_URL, anchor), corpus_document_id=document.id, chunk_index=index,
            chunk_text=piece["text"], sentence_embedding=vector.tolist(),
            metadata_json={key: value for key, value in piece.items() if key != "text"},
        ))
    document.metadata_json = {**metadata, "index_version": version, "sentence_model": model}
    db.session.flush()
    return len(passages)


def index_uploaded_document(document, ocr: dict, registry) -> CorpusDocument:
    db.session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:id, 314))"), {"id": str(document.id)})
    source = CorpusDocument.query.filter_by(source_type="manual", source_id=str(document.id)).one_or_none()
    if source is None:
        source = CorpusDocument(source_type="manual", source_id=str(document.id), domain="legal",
                                title=document.title, full_text=ocr["full_text"])
        db.session.add(source)
        db.session.flush()
    source.title, source.full_text = document.title, ocr["full_text"]
    source.citations = ocr.get("citations") or []
    source.keywords = ocr.get("keywords") or []
    source.metadata_json = {**(source.metadata_json or {}), "owner_user_id": document.user_id}
    index_document(source, ocr.get("pages") or [], registry)
    rebuild_edges([source])
    return source


def rebuild_public_graph() -> None:
    documents = CorpusDocument.query.filter(
        CorpusDocument.domain == "legal", CorpusDocument.source_type == "local_pdf",
        CorpusDocument.metadata_json["superseded_by"].astext.is_(None),
    ).all()
    for document in documents:
        metadata = document.metadata_json or {}
        db.session.execute(text("DELETE FROM legal_case_aliases WHERE corpus_document_id = :id"), {"id": document.id})
        if metadata.get("kind") == "reference" or " v " not in f" {legal_key(document.title)} ":
            continue
        names = [Path(value["file_name"]).stem.replace("_", " ").partition(" on ")[0]
                 for value in metadata.get("variants", [])]
        names = [legal_key(value) for value in [document.title, *names]]
        aliases = {name: True for name in names}
        party_suffix = r"\b(?:and (?:ors|others|anr|another)|etc|dead by|the)\b"
        for name in names:
            shortened = " ".join(re.sub(party_suffix, "", name).split())
            aliases[shortened] = True
            lead = shortened.partition(" v ")[0]
            if len(lead.split()) >= 2 and "state of" not in lead and "union of" not in lead:
                aliases.setdefault(lead, False)
        header = document.full_text[:1200].split("JUDGMENT", 1)[0]
        aliases.update({legal_key(match.group()): True for match in _CITATION.finditer(header)})
        for alias, can_link in sorted(aliases.items()):
            if 9 <= len(alias) <= 255:
                db.session.execute(text("""
                    INSERT INTO legal_case_aliases(corpus_document_id, alias, match_mentions)
                    VALUES (:id, :alias, :can_link)
                """), {"id": document.id, "alias": alias, "can_link": can_link})
    rebuild_edges(documents + CorpusDocument.query.filter_by(source_type="manual").all())


def rebuild_edges(documents: list[CorpusDocument]) -> None:
    aliases: dict[str, set] = defaultdict(set)
    for case_id, alias in db.session.execute(text("SELECT corpus_document_id, alias FROM legal_case_aliases WHERE match_mentions")):
        aliases[alias].add(case_id)
    unambiguous = {alias: next(iter(ids)) for alias, ids in aliases.items() if len(ids) == 1}
    for document in documents:
        db.session.execute(text("DELETE FROM legal_edges WHERE source_id = :id"), {"id": document.id})
        chunks = CorpusChunk.query.filter_by(corpus_document_id=document.id).order_by(CorpusChunk.chunk_index)
        for chunk in chunks.yield_per(128):
            paragraph = chunk.chunk_text
            normalized = f" {legal_key(paragraph)} "
            for alias, target in unambiguous.items():
                if target != document.id and f" {alias} " in normalized:
                    _add_edge(document.id, target, None, "CITES", chunk.id)
            for match in _PROVISION.finditer(paragraph):
                kind, number, law = match.groups()
                kind = kind.capitalize()
                if not law:
                    nearby = paragraph[match.end():match.end() + 65]
                    if kind != "Article" or not re.search(r"\bconstitution\b", nearby, re.I):
                        continue
                    law = "Constitution of India"
                canonical = {"ipc": "Indian Penal Code", "crpc": "Code of Criminal Procedure",
                             "constitution": "Constitution of India"}.get(law.casefold(), law)
                name = f"{kind} {number.upper()} · {canonical}"
                vicinity = paragraph[max(match.start() - 90, 0):match.end() + 90]
                relation = "INTERPRETS" if _INTERPRETS.search(vicinity) else "REFERENCES"
                _add_edge(document.id, None, name, relation, chunk.id)


def _add_edge(source, target, provision, relationship, evidence):
    db.session.execute(text("""
        INSERT INTO legal_edges(source_id, target_id, provision, relationship, evidence_id)
        VALUES (:source, :target, :provision, :relationship, :evidence)
        ON CONFLICT DO NOTHING
    """), dict(source=source, target=target, provision=provision, relationship=relationship, evidence=evidence))
