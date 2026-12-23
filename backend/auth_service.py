"""
Core Security & Auth Helpers for APDASETU:
  - Argon2id password hashing (via argon2-cffi)
  - JWT access & refresh tokens (via PyJWT HS256)
  - SHA-256 hashing for opaque verification/reset/refresh tokens stored in MySQL
  - Official Google OAuth 2.0 ID Token verification (google-auth)
  - SMTP email delivery for email verification & password reset
"""

from __future__ import annotations

import hashlib
import os
import secrets
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Dict, Optional, Tuple

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

_ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)

# Cookie & token configuration (configurable via env vars)
ACCESS_TOKEN_COOKIE = "apda_access_token"
REFRESH_TOKEN_COOKIE = "apda_refresh_token"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("JWT_ACCESS_EXPIRE_MINUTES", "60"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("JWT_REFRESH_EXPIRE_DAYS", "30"))
EMAIL_VERIFY_EXPIRE_HOURS = int(os.getenv("EMAIL_VERIFY_EXPIRE_HOURS", "24"))
PASSWORD_RESET_EXPIRE_MINUTES = int(os.getenv("PASSWORD_RESET_EXPIRE_MINUTES", "30"))
JWT_ALGORITHM = "HS256"

# Deterministic fallback only for local dev; always set JWT_SECRET_KEY in production!
_DEV_FALLBACK_KEY = hashlib.sha256(
    (os.getenv("ADMIN_API_KEY", "AapdaSetuLocalAuthSecret2026") + ":jwt").encode("utf-8")
).hexdigest()


def get_jwt_secret() -> str:
    return (os.getenv("JWT_SECRET_KEY") or _DEV_FALLBACK_KEY).strip()


def get_google_client_id() -> str:
    return (os.getenv("GOOGLE_CLIENT_ID") or "").strip()


def get_public_app_url() -> str:
    return (os.getenv("PUBLIC_APP_URL") or "https://aapda-setu-one.vercel.app").rstrip("/")


def hash_password(plain_password: str) -> str:
    """Hash a plain-text password using Argon2id."""
    return _ph.hash(plain_password)


def verify_password(plain_password: str, password_hash: Optional[str]) -> bool:
    """Verify a plain-text password against a stored Argon2id hash."""
    if not password_hash:
        return False
    try:
        return _ph.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: Optional[str]) -> bool:
    if not password_hash:
        return False
    try:
        return _ph.check_needs_rehash(password_hash)
    except Exception:
        return False


def generate_opaque_token() -> Tuple[str, str]:
    """Generate a CSPRNG raw token (for email link) and its SHA-256 hex hash (for DB)."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(user_id: int, email: str, role: str, session_jti: str) -> str:
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "sid": session_jti,
        "typ": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


def create_refresh_token(user_id: int, email: str, role: str) -> Tuple[str, str, str, datetime]:
    """
    Create a refresh JWT bound to a unique jti.
    Returns: (raw_token, jti, refresh_token_hash, expires_at_naive_utc)
    """
    now = datetime.now(timezone.utc)
    expires_aware = now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    jti = uuid.uuid4().hex
    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "jti": jti,
        "typ": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(expires_aware.timestamp()),
    }
    raw = jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)
    return raw, jti, hash_token(raw), expires_aware.replace(tzinfo=None)


def decode_jwt(token: str, expected_type: str = "access") -> Dict[str, Any]:
    payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALGORITHM])
    if payload.get("typ") != expected_type:
        raise jwt.InvalidTokenError(f"Expected '{expected_type}' token")
    return payload


def verify_google_id_token(credential: str) -> Dict[str, Any]:
    """
    Verify an official Google OAuth 2.0 ID token server-side.
    Never exposes or relies on any client secret in frontend code.
    """
    client_id = get_google_client_id()
    if not client_id:
        raise ValueError("GOOGLE_CLIENT_ID is not configured on the backend server.")

    id_info = google_id_token.verify_oauth2_token(
        credential,
        google_requests.Request(),
        audience=client_id,
    )
    if id_info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise ValueError("Invalid Google token issuer.")
    if not id_info.get("sub") or not id_info.get("email"):
        raise ValueError("Google token is missing required user claims.")
    return id_info


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def send_auth_email(to_email: str, subject: str, text_body: str, html_body: Optional[str] = None) -> Tuple[bool, str]:
    """
    Send verification or password-reset email using existing SMTP env vars.
    Falls back cleanly to server-side logging in local development when SMTP is unset.
    """
    host = (os.getenv("SMTP_HOST") or "").strip()
    user = (os.getenv("SMTP_USER") or "").strip()
    password = os.getenv("SMTP_PASSWORD") or ""
    from_email = (os.getenv("SMTP_FROM") or user or "no-reply@apdasetu.in").strip()
    port = int(os.getenv("SMTP_PORT", "587"))

    if not all([host, user, password]):
        print(f"\n[APDASETU AUTH EMAIL - SMTP NOT CONFIGURED]")
        print(f"To: {to_email}\nSubject: {subject}\n{text_body}\n")
        return False, "SMTP not configured (email logged to server console)."

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_email
    msg["To"] = to_email
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15) as server:
                server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                if _env_bool("SMTP_USE_TLS", True):
                    server.starttls()
                server.login(user, password)
                server.send_message(msg)
        return True, "Email sent"
    except Exception as exc:
        print(f"WARNING: Failed to send auth email to {to_email}: {exc}")
        return False, str(exc)
