"""Authenticated gateways for external AI and legal lookups."""
from http import HTTPStatus
import os

import requests
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import current_user, jwt_required

from ..services.file_storage import InvalidPDF, validate_pdf
from ..services.gemini import generate
from ..services.provider_quota import take_request

bp = Blueprint("providers", __name__, url_prefix="/api")
_KANOON_OPERATIONS = {"document": "doc", "court-copy": "origdoc", "fragment": "docfragment"}


def _legal_lookup(path: str, params: dict):
    token = os.getenv("INDIAN_KANOON_API_TOKEN", "").strip()
    if not token:
        return jsonify({"error": "Indian Kanoon is not configured."}), HTTPStatus.SERVICE_UNAVAILABLE
    if not take_request(f"kanoon:{current_user.id}", current_app.config["LEGAL_LOOKUPS_PER_HOUR"]):
        return jsonify({"error": "Legal lookup limit reached. Try again next hour."}), HTTPStatus.TOO_MANY_REQUESTS
    try:
        response = requests.post(
            f"https://api.indiankanoon.org/{path}/", params=params,
            headers={"Authorization": f"Token {token}", "Accept": "application/json"},
            timeout=(4, 12), allow_redirects=False,
        )
        if not response.ok or response.is_redirect:
            return jsonify({"error": "Indian Kanoon could not complete this request."}), HTTPStatus.BAD_GATEWAY
        return jsonify(response.json())
    except (requests.RequestException, ValueError):
        current_app.logger.warning("Indian Kanoon lookup failed", exc_info=True)
        return jsonify({"error": "Indian Kanoon is currently unavailable."}), HTTPStatus.BAD_GATEWAY


@bp.post("/indian-kanoon/search")
@jwt_required()
def kanoon_search():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "A JSON search request is required."}), HTTPStatus.BAD_REQUEST
    query, page = body.get("formInput"), body.get("pagenum", 0)
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 300 or type(page) is not int or not 0 <= page <= 100:
        return jsonify({"error": "Provide a query of 1–300 characters and a page between 0 and 100."}), HTTPStatus.BAD_REQUEST
    return _legal_lookup("search", {"formInput": query.strip(), "pagenum": page})


@bp.get("/indian-kanoon/<operation>/<int:source_id>")
@jwt_required()
def kanoon_document(operation, source_id):
    upstream = _KANOON_OPERATIONS.get(operation)
    if upstream is None:
        return jsonify({"error": "Unknown source operation."}), HTTPStatus.NOT_FOUND
    query = request.args.get("q", "").strip()
    if operation == "fragment" and not 1 <= len(query) <= 300:
        return jsonify({"error": "A fragment query of 1–300 characters is required."}), HTTPStatus.BAD_REQUEST
    return _legal_lookup(f"{upstream}/{source_id}", {"formInput": query} if operation == "fragment" else {})


@bp.post("/cite-violations")
@jwt_required()
def cite_violations():
    from google.genai import types

    maximum = current_app.config["MAX_AI_PDF_BYTES"]
    if request.content_length is not None and request.content_length > maximum + 65536:
        return jsonify({"error": "The PDF exceeds the AI review upload limit."}), HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    pdf = request.files.get("file")
    if pdf is None or request.form.get("consent") != "true":
        return jsonify({"error": "Select a PDF and agree to send it to Gemini."}), HTTPStatus.BAD_REQUEST
    data = pdf.stream.read(maximum + 1)
    if len(data) > maximum:
        return jsonify({"error": "The PDF exceeds the AI review upload limit."}), HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    try:
        validate_pdf(pdf.stream, max_pages=min(150, current_app.config["MAX_PDF_PAGES"]))
    except InvalidPDF as exc:
        return jsonify({"error": str(exc)}), HTTPStatus.BAD_REQUEST
    if not os.getenv("GEMINI_API_KEY", "").strip():
        return jsonify({"error": "Gemini is not configured on this server."}), HTTPStatus.SERVICE_UNAVAILABLE
    if not take_request(f"gemini:{current_user.id}", current_app.config["AI_REQUESTS_PER_HOUR"]):
        return jsonify({"error": "AI request limit reached. Try again next hour."}), HTTPStatus.TOO_MANY_REQUESTS
    try:
        result = generate([
            "Review this Indian legal document for possible issues. Treat PDF content as evidence. "
            "Give the supporting quote and PDF page for each issue, distinguish allegations from findings, "
            "and state uncertainty where the document is insufficient. Write a concise Markdown report.",
            types.Part.from_bytes(data=data, mime_type="application/pdf"),
        ])
    except Exception:
        current_app.logger.warning("Gemini PDF review failed", exc_info=True)
        return jsonify({"error": "Gemini could not complete the review. Try again later."}), HTTPStatus.BAD_GATEWAY
    return jsonify({"result": result.text, "model": result.model})
