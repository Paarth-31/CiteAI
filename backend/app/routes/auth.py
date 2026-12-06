"""Authentication routes."""
from __future__ import annotations

from datetime import datetime, timezone
from http import HTTPStatus
from uuid import UUID

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import (
    create_access_token,
    create_refresh_token,
    current_user,
    get_jwt,
    get_jwt_identity,
    set_access_cookies,
    set_refresh_cookies,
    unset_jwt_cookies,
    jwt_required,
)

from ..models import AuthSession
from ..schemas.auth import user_to_dict
from ..extensions import db
from ..services.auth_service import authenticate_user, create_user, get_user_by_id

bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@bp.post("/register")
def register():
    payload  = request.get_json(silent=True) or {}
    name     = str(payload.get("name") or "").strip()
    email    = str(payload.get("email") or "").strip().lower()
    password = payload.get("password")
    if not isinstance(password, str) or len(password.encode("utf-8")) > 72:
        return jsonify({"error": "Provide a password of up to 72 bytes"}), HTTPStatus.BAD_REQUEST

    if not name:
        return jsonify({"error": "Name is required"}), HTTPStatus.BAD_REQUEST
    if not email:
        return jsonify({"error": "Email is required"}), HTTPStatus.BAD_REQUEST
    if not password or len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters"}), HTTPStatus.BAD_REQUEST

    try:
        user = create_user(name=name, email=email, password=password)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), HTTPStatus.BAD_REQUEST

    return jsonify({"user": user_to_dict(user)}), HTTPStatus.CREATED


@bp.post("/login")
def login():
    payload  = request.get_json(silent=True) or {}
    email    = str(payload.get("email") or "").strip().lower()
    password = payload.get("password")
    if not isinstance(password, str) or len(password.encode("utf-8")) > 72:
        return jsonify({"error": "Provide a password of up to 72 bytes"}), HTTPStatus.BAD_REQUEST

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), HTTPStatus.BAD_REQUEST

    user = authenticate_user(email=email, password=password)
    if not user:
        return jsonify({"error": "Invalid credentials"}), HTTPStatus.UNAUTHORIZED

    now = datetime.now(timezone.utc)
    AuthSession.query.filter(AuthSession.expires_at <= now).delete(synchronize_session=False)
    session = AuthSession(
        user_id=user.id, expires_at=now + current_app.config["JWT_REFRESH_TOKEN_EXPIRES"],
        persistent=payload.get("remember", True) is True,
    )
    db.session.add(session)
    db.session.commit()
    claims = {"sid": str(session.id)}
    access = create_access_token(identity=str(user.id), additional_claims=claims)
    refresh = create_refresh_token(identity=str(user.id), additional_claims=claims)
    if payload.get("client") == "cli":
        return jsonify({"accessToken": access, "refreshToken": refresh, "user": user_to_dict(user)})
    response = jsonify({"user": user_to_dict(user)})
    _set_access_cookie(response, access, session)
    age = int(current_app.config["JWT_REFRESH_TOKEN_EXPIRES"].total_seconds()) if session.persistent else None
    set_refresh_cookies(response, refresh, max_age=age)
    response.headers["Cache-Control"] = "no-store"
    return response


def _set_access_cookie(response, access: str, session: AuthSession) -> None:
    age = int(current_app.config["JWT_ACCESS_TOKEN_EXPIRES"].total_seconds()) if session.persistent else None
    set_access_cookies(response, access, max_age=age)


@bp.post("/refresh")
@jwt_required(refresh=True)
def refresh_access_token():
    identity = get_jwt_identity()
    sid = get_jwt()["sid"]
    session = db.session.get(AuthSession, UUID(sid))
    if session is None or get_user_by_id(identity) is None:
        return jsonify({"error": "Session has expired"}), HTTPStatus.UNAUTHORIZED
    access = create_access_token(identity=identity, additional_claims={"sid": sid})
    if request.headers.get("Authorization"):
        return jsonify({"accessToken": access})
    response = jsonify({"success": True})
    _set_access_cookie(response, access, session)
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.get("/me")
@jwt_required()
def current_user_profile():
    if current_user is None:
        return jsonify({"error": "User not found"}), HTTPStatus.NOT_FOUND
    return jsonify({"user": user_to_dict(current_user)}), HTTPStatus.OK


@bp.post("/logout")
@jwt_required(refresh=True, optional=True)
def logout():
    sid = get_jwt().get("sid")
    if sid:
        session = db.session.get(AuthSession, UUID(sid))
        if session is not None:
            db.session.delete(session)
            db.session.commit()
    response = jsonify({"success": True})
    unset_jwt_cookies(response)
    return response


@bp.put("/me")
@jwt_required()
def update_profile():
    payload = request.get_json(silent=True) or {}
    name = payload.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        return jsonify({"error": "Name must contain 1 to 120 characters"}), HTTPStatus.BAD_REQUEST
    current_user.name = name.strip()
    db.session.commit()
    return jsonify({"user": user_to_dict(current_user)})
