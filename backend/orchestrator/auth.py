"""Google OAuth and session tokens for the orchestrator."""
from __future__ import annotations

import os

from google.auth.transport import requests
from google.oauth2 import id_token
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
SESSION_SECRET = os.getenv("SESSION_SECRET", "default-insecure-secret-please-change-in-prod")

_serializer = URLSafeTimedSerializer(SESSION_SECRET)


def verify_google_token(token: str) -> dict:
    if not GOOGLE_CLIENT_ID:
        raise ValueError("GOOGLE_CLIENT_ID is not configured on the backend.")
    try:
        return id_token.verify_oauth2_token(token, requests.Request(), GOOGLE_CLIENT_ID)
    except ValueError as e:
        raise ValueError(f"Invalid Google ID token: {e}") from e


def create_session_token(user_id: str) -> str:
    return _serializer.dumps({"user_id": user_id})


def verify_session_token(token: str, max_age: int = 86400 * 7) -> str:
    try:
        data = _serializer.loads(token, max_age=max_age)
        user_id = data.get("user_id")
        if not user_id:
            raise ValueError("Invalid session token payload")
        return user_id
    except SignatureExpired as e:
        raise ValueError("Session token expired") from e
    except BadSignature as e:
        raise ValueError("Invalid session token") from e
