"""Durable PostgreSQL document queue and worker."""
from datetime import datetime, timedelta, timezone

from flask import current_app
from sqlalchemy import or_, text

from ..extensions import db
from ..models import Document, DocumentJob
from .document_pipeline import add_document_to_corpus, run_document_pipeline
from .file_storage import stored_pdf_path

_ACTIVE_STATES = ("queued", "running")
_RECOVERY_INTERVAL = timedelta(minutes=10)
_MAX_ATTEMPTS = 3


def active_job(document_id):
    return DocumentJob.query.filter(DocumentJob.document_id == document_id,
                                    DocumentJob.status.in_(_ACTIVE_STATES)).one_or_none()


def queue_document(document: Document, action: str, *, force: bool = False) -> DocumentJob:
    Document.query.filter_by(id=document.id).with_for_update().one()
    job = active_job(document.id)
    if job is None:
        job = DocumentJob(document_id=document.id, action=action, status="queued", force=force)
        db.session.add(job)
    if document.status != "completed":
        document.update_status("pending")
    db.session.commit()
    return job


def job_payload(job: DocumentJob) -> dict:
    return {"id": str(job.id), "document_id": str(job.document_id), "action": job.action,
            "status": job.status, "result": job.result, "error": job.error}


def run_next_job() -> bool:
    stale_before = datetime.now(timezone.utc) - _RECOVERY_INTERVAL
    eligible = (
        DocumentJob.query.filter(or_(
            DocumentJob.status == "queued",
            (DocumentJob.status == "running") & (DocumentJob.started_at < stale_before),
        )).order_by(DocumentJob.created_at).limit(8).with_for_update(skip_locked=True).all()
    )
    if not eligible:
        db.session.rollback()
        return False
    with db.engine.connect() as lease:
        for job in eligible:
            key = {"document": str(job.document_id)}
            if not lease.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(:document, 313))"), key):
                continue
            lease.commit()
            try:
                _execute(job)
            finally:
                lease.execute(text("SELECT pg_advisory_unlock(hashtextextended(:document, 313))"), key)
                lease.commit()
            return True
    db.session.rollback()
    return False


def _execute(job: DocumentJob) -> None:
    job_id = job.id
    document = db.session.get(Document, job.document_id)
    if document is None:
        db.session.rollback()
        return
    if job.attempts >= _MAX_ATTEMPTS:
        job.status = "failed"
        job.error = "Processing was interrupted. Start a new attempt."
        if document.status != "completed":
            document.update_status("failed")
        db.session.commit()
        return
    job.status = "running"
    job.attempts += 1
    job.started_at = datetime.now(timezone.utc)
    if document.status != "completed":
        document.update_status("processing")
    db.session.commit()
    try:
        path = stored_pdf_path(document.storage_key)
        if path is None or not path.is_file():
            raise FileNotFoundError("The uploaded PDF is missing.")
        if job.action == "analyze":
            result = run_document_pipeline(document, path, force=job.force)
            result = {key: result[key] for key in ("num_nodes", "num_edges", "num_citations_saved")}
        else:
            result = add_document_to_corpus(document, path)
        job.result, job.status, job.error = result, "completed", None
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Document job %s failed", job_id)
        job = db.session.get(DocumentJob, job_id)
        if job is not None:
            job.status = "failed"
            job.error = "Processing failed. Check the PDF and worker configuration, then retry."
            if document.status != "completed":
                document.update_status("failed")
            db.session.commit()
