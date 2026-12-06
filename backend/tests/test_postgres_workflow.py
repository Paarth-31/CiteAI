"""PostgreSQL integration coverage using an explicitly opted-in disposable DB."""
import os
from pathlib import Path
from types import SimpleNamespace
import uuid

import numpy as np
import pytest
from sqlalchemy import text

from app import create_app
from app.extensions import db, model_registry
from app.models import CorpusChunk, CorpusDocument
from app.services.document_jobs import run_next_job
from app.services.graphrag import parse_grounded_answer, retrieve
from app.services.legal_index import case_snapshot, index_document, page_passages, rebuild_public_graph
from app.services.paths import project_root


def test_page_passages_retain_page_and_offsets():
    pages = [{"page": 2, "text": "  First page passage."}, {"page": 5, "text": "A case.\n\nAnother paragraph."}]
    passages = page_passages(pages, "")
    assert [p["page"] for p in passages] == [2, 5, 5]
    for p in passages:
        source = next(page["text"] for page in pages if page["page"] == p["page"])
        assert source[p["start_char"]:p["end_char"]] == p["text"]


def test_case_inventory_deduplicates_known_editions():
    entries = case_snapshot(project_root() / "corpus" / "legal_pdfs")
    assert len(entries) == 23
    assert sum(len(e["variants"]) for e in entries) == 24


def test_gemini_claim_must_reference_retrieved_evidence():
    payload = '{"insufficient_evidence":false,"claims":[{"text":"A claim","evidence_ids":["p1"]}]}'
    assert parse_grounded_answer(payload, {"p1"}).claims[0].text == "A claim"
    with pytest.raises(ValueError, match="missing evidence"):
        parse_grounded_answer(payload, {"p2"})


@pytest.fixture
def integration_app(tmp_path, monkeypatch):
    if os.getenv("CITEAI_TEST_POSTGRES") != "1":
        pytest.skip("Set CITEAI_TEST_POSTGRES=1 with a disposable initialized database.")
    app = create_app()
    app.config.update(TESTING=True, UPLOAD_FOLDER=str(tmp_path))
    registry = SimpleNamespace(
        encode=lambda pieces, **kwargs: np.repeat(np.ones((1, 384), dtype=np.float32), len(pieces), axis=0)
    )
    legal_registry = SimpleNamespace(
        encode=lambda pieces: np.repeat(np.ones((1, 768), dtype=np.float32), len(pieces), axis=0)
    )
    monkeypatch.setattr(model_registry, "get_sentence_model", lambda: registry)
    monkeypatch.setattr(model_registry, "get_legalbert_encoder", lambda: legal_registry)
    return app


def _sign_in(client):
    credentials = {"email": f"{uuid.uuid4()}@example.test", "password": "integration-test-password", "name": "Test account"}
    assert client.post("/api/auth/register", json=credentials).status_code == 201
    response = client.post("/api/auth/login", json=credentials)
    assert response.status_code == 200 and "accessToken" not in response.json
    assert any("HttpOnly" in header for header in response.headers.getlist("Set-Cookie"))
    return response.json["user"]["id"]


def _csrf(client, *, refresh=False):
    name = "csrf_refresh_token" if refresh else "csrf_access_token"
    return {"X-CSRF-TOKEN": client.get_cookie(name).value}


def test_private_upload_worker_and_session(integration_app):
    owner, other = integration_app.test_client(), integration_app.test_client()
    _sign_in(owner)
    _sign_in(other)
    file = project_root() / "corpus/legal_pdfs/Babu_vs_State_Of_Kerala_on_11_August_2010.PDF"
    with file.open("rb") as stream:
        response = owner.post("/api/documents/upload", headers=_csrf(owner),
                              data={"file": (stream, "test.pdf")})
    assert response.status_code == 201, response.json
    document = response.json["document"]
    assert owner.head(document["fileUrl"]).status_code == 200
    assert other.get(document["fileUrl"]).status_code == 404
    preview = f"/api/documents/{document['id']}/preview/1"
    image = owner.get(preview)
    assert image.mimetype == "image/png" and image.data.startswith(b"\x89PNG")
    assert other.get(preview).status_code == 404
    assert integration_app.test_client().get(document["fileUrl"]).status_code == 401
    job_path = f"/api/ocr/process/{document['id']}"
    assert owner.post(job_path).status_code == 401
    queued = owner.post(job_path, headers=_csrf(owner))
    assert queued.status_code == 202, queued.json
    job = queued.json["job"]
    assert owner.post(job_path, headers=_csrf(owner)).json["job"]["id"] == job["id"]
    status_url = f"/api/documents/jobs/{job['id']}"
    assert other.get(status_url).status_code == 404
    with integration_app.app_context():
        assert run_next_job()
    finished = owner.get(status_url)
    assert finished.json["job"]["status"] == "completed", finished.json
    assert owner.post(f"/api/ocr/query/{document['id']}", headers=_csrf(owner),
                      json={"query": "What legal evidence is available?", "mode": "vector"}).status_code == 200
    assert owner.delete(f"/api/documents/{document['id']}", headers=_csrf(owner)).status_code == 200
    assert owner.get(document["fileUrl"]).status_code == 404
    stale_cookie = owner.get_cookie("refresh_token_cookie", path="/api/auth").value
    stale_csrf = _csrf(owner, refresh=True)["X-CSRF-TOKEN"]
    assert owner.post("/api/auth/logout", headers=_csrf(owner, refresh=True)).status_code == 200
    assert owner.post("/api/auth/refresh", headers={"Authorization": f"Bearer {stale_cookie}",
                                                   "X-CSRF-TOKEN": stale_csrf}).status_code == 401


def test_all_retrievers_use_corpus_and_follow_two_hops(integration_app):
    titles = ["Fixture Alpha v State", "Fixture Bravo v State", "Fixture Charlie v State"]
    bodies = [f"The court considered {titles[1]} on evidence and conviction.",
              f"The court considered {titles[2]} when assessing witness testimony.",
              "The witness testimony concerned evidence and conviction."]
    prefix = f"test-{uuid.uuid4()}"
    with integration_app.app_context():
        documents = []
        for idx, (title, body) in enumerate(zip(titles, bodies, strict=True)):
            doc = CorpusDocument(source_type="local_pdf", domain="legal", source_id=f"{prefix}-{idx}",
                                 title=title, full_text=body, metadata_json={"court": "Fixture Supreme Court", "decision_year": 1980 + idx})
            db.session.add(doc)
            db.session.flush()
            index_document(doc, [{"page": 1, "text": body}], model_registry)
            documents.append(doc)
        try:
            rebuild_public_graph()
            db.session.commit()
            question = "Which cases are linked from Fixture Alpha v State by evidence and conviction?"
            assert retrieve(question, "vector", model_registry).evidence
            graph = retrieve(question, "graph", model_registry)
            assert any(edge["depth"] == 2 and titles[2] in edge["path"] for edge in graph.relationships), graph
            assert all(row["page"] == 1 for row in graph.evidence)
            hybrid = retrieve(question, "hybrid", model_registry)
            assert hybrid.evidence and hybrid.relationships
            scoped = retrieve(question, "vector", model_registry, court="Fixture Supreme Court", year_to=1980)
            assert scoped.evidence and {source["title"] for source in scoped.evidence} == {titles[0]}
        finally:
            db.session.execute(text("DELETE FROM corpus_documents WHERE source_id LIKE :prefix"), {"prefix": prefix + "%"})
            db.session.commit()
