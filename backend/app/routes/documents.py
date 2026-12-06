"""Document upload and management routes."""
from __future__ import annotations

from http import HTTPStatus
from urllib.parse import urlsplit

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_jwt_extended import current_user, jwt_required
from sqlalchemy import text
from werkzeug.utils import secure_filename

from ..extensions import db
from ..models import CorpusDocument, Document, DocumentJob
from ..schemas import document_to_dict
from ..services.document_jobs import active_job, job_payload, queue_document
from ..services.file_storage import InvalidPDF, pdf_page_response, remove_queued_file, save_upload, stored_pdf_path

bp = Blueprint("documents", __name__, url_prefix="/api/documents")

_ALLOWED_MIME = {"application/pdf"}


# ── List ──────────────────────────────────────────────────────────────────────
@bp.get("")
@jwt_required()
def list_documents():
    query = Document.query.filter_by(user_id=str(current_user.id))

    search = request.args.get("search", "").strip()
    if search:
        query = query.filter(Document.title.ilike(f"%{search}%"))

    status = request.args.get("status", "").strip()
    if status:
        query = query.filter(Document.status == status)

    limit = max(1, min(request.args.get("limit", 20, type=int), 100))
    offset = max(request.args.get("offset", 0, type=int), 0)

    docs = (
        query.order_by(Document.upload_date.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return jsonify([document_to_dict(d) for d in docs])


# ── Upload (fast path — OCR deferred) ─────────────────────────────────────────
@bp.post("/upload")
@jwt_required()
def upload_document_file():
    """Save uploaded PDF and return immediately.

    OCR, citation graph, and inference are NOT run here.
    Call POST /api/ocr/process/<id> after upload to trigger processing.
    This keeps upload response time under 500 ms regardless of file size.
    """
    if "file" not in request.files:
        return jsonify({"error": "No file in request"}), HTTPStatus.BAD_REQUEST

    file = request.files["file"]
    if not file or file.filename == "":
        return jsonify({"error": "No file selected"}), HTTPStatus.BAD_REQUEST

    if file.mimetype not in _ALLOWED_MIME:
        return jsonify({"error": "Only PDF files are allowed"}), HTTPStatus.BAD_REQUEST

    safe_name = secure_filename(file.filename) or "document.pdf"
    try:
        storage_path = save_upload(file)
    except InvalidPDF as exc:
        return jsonify({"error": str(exc)}), HTTPStatus.BAD_REQUEST

    document = Document(
        title    = safe_name.rsplit(".", 1)[0],
        storage_key = storage_path.name,
        file_url = "",
        file_size = storage_path.stat().st_size,
        status   = "pending",           # will move to "processing" → "completed"
        user_id  = str(current_user.id),
    )
    db.session.add(document)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        storage_path.unlink(missing_ok=True)
        raise

    return jsonify({
        "document": document_to_dict(document),
        "message":  "File uploaded. Call /api/ocr/process/<id> to start processing.",
    }), HTTPStatus.CREATED


# ── Create (URL-based, no file) ───────────────────────────────────────────────
@bp.post("/<uuid:document_id>/add-to-db")
@jwt_required()
def add_to_db(document_id: str):
    """OCR and index an uploaded PDF into the owner's local PostgreSQL corpus."""
    document = _get_or_404(document_id)
    if document is None:
        return jsonify({"error": "Document not found"}), HTTPStatus.NOT_FOUND
    file_path = stored_pdf_path(document.storage_key)
    if file_path is None or not file_path.is_file():
        return jsonify({"error": "Uploaded PDF not found"}), HTTPStatus.NOT_FOUND
    job = queue_document(document, "index")
    if job.action != "index":
        return jsonify({"error": "An analysis job is already running."}), HTTPStatus.CONFLICT
    return jsonify({"success": True, "job": job_payload(job)}), HTTPStatus.ACCEPTED


@bp.get("/jobs/<uuid:job_id>")
@jwt_required()
def get_document_job(job_id):
    job = (DocumentJob.query.join(Document)
           .filter(DocumentJob.id == job_id, Document.user_id == str(current_user.id)).one_or_none())
    if job is None:
        return jsonify({"error": "Job not found"}), HTTPStatus.NOT_FOUND
    return jsonify({"job": job_payload(job)})


# ── Create (URL-based, no file) ───────────────────────────────────────────────
@bp.post("")
@jwt_required()
def create_document():
    payload   = request.get_json(silent=True) or {}
    title     = (payload.get("title") or "").strip()
    file_url  = (payload.get("fileUrl") or "").strip()
    file_size = payload.get("fileSize")

    if not title:
        return jsonify({"error": "Title is required"}), HTTPStatus.BAD_REQUEST
    try:
        external = urlsplit(file_url)
    except ValueError:
        return jsonify({"error": "fileUrl must be an HTTP or HTTPS URL"}), HTTPStatus.BAD_REQUEST
    if external.scheme not in {"http", "https"} or not external.hostname or external.username:
        return jsonify({"error": "fileUrl must be an HTTP or HTTPS URL"}), HTTPStatus.BAD_REQUEST

    try:
        file_size_val = int(file_size)
        if file_size_val <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": "fileSize must be a positive integer"}), HTTPStatus.BAD_REQUEST

    doc = Document(
        title=title, file_url=file_url,
        file_size=file_size_val, user_id=str(current_user.id),
    )
    db.session.add(doc)
    db.session.commit()
    return jsonify({"document": document_to_dict(doc)}), HTTPStatus.CREATED


# ── Get ───────────────────────────────────────────────────────────────────────
@bp.get("/<uuid:document_id>")
@jwt_required()
def get_document(document_id: str):
    doc = _get_or_404(document_id)
    if doc is None:
        return jsonify({"error": "Document not found"}), HTTPStatus.NOT_FOUND
    return jsonify({"document": document_to_dict(doc, include_citations=True, include_ocr=True)})


# ── Update ────────────────────────────────────────────────────────────────────
@bp.put("/<uuid:document_id>")
@jwt_required()
def update_document(document_id: str):
    doc = _get_or_404(document_id)
    if doc is None:
        return jsonify({"error": "Document not found"}), HTTPStatus.NOT_FOUND

    payload = request.get_json(silent=True) or {}

    if "title" in payload:
        title = (payload["title"] or "").strip()
        if not title:
            return jsonify({"error": "Title cannot be empty"}), HTTPStatus.BAD_REQUEST
        doc.title = title

    db.session.commit()
    return jsonify({"document": document_to_dict(doc)}), HTTPStatus.OK


# ── Delete ────────────────────────────────────────────────────────────────────
@bp.delete("/<uuid:document_id>")
@jwt_required()
def delete_document(document_id: str):
    doc = _get_or_404(document_id, lock=True)
    if doc is None:
        return jsonify({"error": "Document not found"}), HTTPStatus.NOT_FOUND

    if active_job(doc.id):
        return jsonify({"error": "Wait for the document job to finish before deleting it."}), HTTPStatus.CONFLICT
    key = doc.storage_key
    if key:
        db.session.execute(text("INSERT INTO file_deletions(storage_key) VALUES (:key) ON CONFLICT DO NOTHING"),
                           {"key": key})
    corpus = CorpusDocument.query.filter_by(source_type="manual", source_id=str(doc.id)).one_or_none()
    if corpus is not None:
        db.session.delete(corpus)
    db.session.delete(doc)
    db.session.commit()
    if key:
        remove_queued_file(key)
    return jsonify({"success": True}), HTTPStatus.OK


@bp.get("/<uuid:document_id>/file")
@jwt_required()
def download_document(document_id):
    document = _get_or_404(document_id)
    path = stored_pdf_path(document.storage_key) if document else None
    if path is None or not path.is_file():
        return jsonify({"error": "File not found"}), HTTPStatus.NOT_FOUND
    response = send_file(path, mimetype="application/pdf", max_age=0)
    response.cache_control.private = True
    response.cache_control.no_store = True
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "sandbox"
    return response


@bp.get("/<uuid:document_id>/preview/<int:page_number>")
@jwt_required()
def preview_document(document_id, page_number):
    document = _get_or_404(document_id)
    path = stored_pdf_path(document.storage_key) if document else None
    if path is None or not path.is_file():
        return jsonify({"error": "File not found"}), HTTPStatus.NOT_FOUND
    return pdf_page_response(path, page_number, private=True)


# ── Helper ────────────────────────────────────────────────────────────────────
def _get_or_404(document_id: str, *, lock: bool = False):
    query = Document.query.filter_by(id=document_id, user_id=str(current_user.id))
    return (query.with_for_update() if lock else query).one_or_none()
