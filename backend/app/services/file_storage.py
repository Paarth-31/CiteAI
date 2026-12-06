"""Private storage for server-issued PDF keys."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import re
import uuid

from flask import abort, current_app, send_file
from sqlalchemy import text

from ..extensions import db

_STORAGE_KEY = re.compile(r"[a-f0-9]{32}(?:_[A-Za-z0-9_.-]{1,222}|\.pdf)\Z")


class InvalidPDF(ValueError):
    pass


def stored_pdf_path(key: str | None) -> Path | None:
    if not isinstance(key, str) or not _STORAGE_KEY.fullmatch(key):
        return None
    root = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    candidate = root / key
    return candidate if not candidate.is_symlink() and candidate.resolve().parent == root else None


def validate_pdf(stream, *, max_pages: int) -> None:
    import pdfplumber

    try:
        stream.seek(0)
        if b"%PDF-" not in stream.read(1024):
            raise InvalidPDF("Only valid PDF files are allowed.")
        stream.seek(0)
        with pdfplumber.open(stream) as document:
            if not 0 < len(document.pages) <= max_pages:
                raise InvalidPDF(f"The PDF must have between 1 and {max_pages} pages.")
    except InvalidPDF:
        raise
    except Exception as exc:
        raise InvalidPDF("The PDF could not be read. Check that it is valid and unlocked.") from exc
    finally:
        stream.seek(0)


def save_upload(upload) -> Path:
    validate_pdf(upload.stream, max_pages=current_app.config["MAX_PDF_PAGES"])
    path = stored_pdf_path(f"{uuid.uuid4().hex}.pdf")
    if path is None:
        raise OSError("Unable to allocate an upload path.")
    destination = path.open("xb")
    try:
        with destination:
            upload.save(destination)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return path


def remove_queued_file(key: str | None = None) -> bool:
    """Delete a committed tombstone. A worker can safely retry after a crash."""
    pending = db.session.scalar(text("""
        SELECT storage_key FROM file_deletions
        WHERE next_attempt_at <= now() AND (CAST(:key AS varchar) IS NULL OR storage_key = :key)
        ORDER BY next_attempt_at
        LIMIT 1 FOR UPDATE SKIP LOCKED
    """), {"key": key})
    if pending is None:
        db.session.rollback()
        return False
    path = stored_pdf_path(pending)
    try:
        if path is not None:
            path.unlink(missing_ok=True)
    except OSError:
        db.session.execute(text("""
            UPDATE file_deletions SET next_attempt_at = now() + interval '5 minutes'
            WHERE storage_key = :key
        """), {"key": pending})
        current_app.logger.warning("Private PDF cleanup will be retried.", exc_info=True)
    else:
        db.session.execute(text("DELETE FROM file_deletions WHERE storage_key = :key"), {"key": pending})
    db.session.commit()
    return True


def pdf_page_response(path: Path, page_number: int, *, private: bool):
    """Render one bounded PDF page without relying on embedded PDF viewers."""
    import pypdfium2 as pdfium

    try:
        with closing(pdfium.PdfDocument(str(path))) as document:
            if not 1 <= page_number <= len(document):
                abort(404)
            with closing(document[page_number - 1]) as page:
                width, height = page.get_size()
                if min(width, height) <= 0:
                    abort(422)
                scale = min(1.7, 1440 / max(width, height))
                with closing(page.render(scale=scale)) as bitmap:
                    output = BytesIO()
                    bitmap.to_pil().save(output, format="PNG")
    except pdfium.PdfiumError:
        abort(422)
    output.seek(0)
    response = send_file(output, mimetype="image/png", max_age=0 if private else 3600)
    response.cache_control.private = private
    response.cache_control.no_store = private
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
