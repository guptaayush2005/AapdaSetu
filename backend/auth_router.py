"""
APDASETU Production Authentication Router (/api/v2/auth/*).

Preserves the legacy demo `/auth/login` endpoint in `backend/main.py` untouched
while providing full MySQL-backed Registration, Email Verification, Login,
Google Sign-In, Persistent Sessions (JWT + HttpOnly cookies + Refresh),
Logout, and Forgot/Reset Password.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

try:
    from backend.auth_db import check_auth_db_health, get_auth_db
    from backend.auth_models import (
        EmailVerificationToken,
        GoogleAccount,
        PasswordResetToken,
        User,
        UserProfile,
        UserSession,
    )
    from backend.auth_service import (
        ACCESS_TOKEN_COOKIE,
        ACCESS_TOKEN_EXPIRE_MINUTES,
        EMAIL_VERIFY_EXPIRE_HOURS,
        PASSWORD_RESET_EXPIRE_MINUTES,
        REFRESH_TOKEN_COOKIE,
        REFRESH_TOKEN_EXPIRE_DAYS,
        create_access_token,
        create_refresh_token,
        decode_jwt,
        generate_opaque_token,
        get_google_client_id,
        get_public_app_url,
        hash_password,
        hash_token,
        password_needs_rehash,
        send_auth_email,
        verify_google_id_token,
        verify_password,
    )
except ImportError:
    from auth_db import check_auth_db_health, get_auth_db
    from auth_models import (
        EmailVerificationToken,
        GoogleAccount,
        PasswordResetToken,
        User,
        UserProfile,
        UserSession,
    )
    from auth_service import (
        ACCESS_TOKEN_COOKIE,
        ACCESS_TOKEN_EXPIRE_MINUTES,
        EMAIL_VERIFY_EXPIRE_HOURS,
        PASSWORD_RESET_EXPIRE_MINUTES,
        REFRESH_TOKEN_COOKIE,
        REFRESH_TOKEN_EXPIRE_DAYS,
        create_access_token,
        create_refresh_token,
        decode_jwt,
        generate_opaque_token,
        get_google_client_id,
        get_public_app_url,
        hash_password,
        hash_token,
        password_needs_rehash,
        send_auth_email,
        verify_google_id_token,
        verify_password,
    )

router = APIRouter(prefix="/api/v2/auth", tags=["Authentication (MySQL)"])

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_PHONE_RE = re.compile(r"^[0-9+\-\s()]{7,20}$")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _normalize_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not _EMAIL_RE.match(cleaned):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    return cleaned


def _validate_password_strength(password: str) -> None:
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters long.")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise HTTPException(
            status_code=400,
            detail="Password must contain at least one letter and one number.",
        )


def _detect_device_type(request: Request) -> str:
    ua = (request.headers.get("user-agent") or "").lower()
    if "apdasetuandroid" in ua or "; wv)" in ua:
        return "android_app"
    if "android" in ua or "iphone" in ua or "ipad" in ua:
        return "mobile_web"
    return "web"


def _extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return "unknown"


def _is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
    return proto == "https" or os.getenv("FORCE_SECURE_COOKIES", "").lower() in {"1", "true"}


def _set_auth_cookies(response: Response, request: Request, access_token: str, refresh_token: str) -> None:
    secure = _is_https_request(request)
    samesite = "lax"
    response.set_cookie(
        key=ACCESS_TOKEN_COOKIE,
        value=access_token,
        httponly=True,
        secure=secure,
        samesite=samesite,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_TOKEN_COOKIE,
        value=refresh_token,
        httponly=True,
        secure=secure,
        samesite=samesite,
        max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_TOKEN_COOKIE, path="/")
    response.delete_cookie(REFRESH_TOKEN_COOKIE, path="/")


def _serialize_user(user: User) -> Dict[str, Any]:
    profile = user.profile
    return {
        "id": user.id,
        "full_name": user.full_name,
        "username": user.email.split("@")[0],
        "display_name": (profile.display_name if profile else user.full_name),
        "email": user.email,
        "mobile_number": user.mobile_number or "",
        "phone": user.mobile_number or "",
        "role": user.role,
        "auth_provider": user.auth_provider,
        "is_email_verified": bool(user.is_email_verified),
        "avatar_url": (profile.avatar_url if profile else None),
        "preferred_language": (profile.preferred_language if profile else "hinglish"),
        "city": (profile.city if profile else None),
        "state": (profile.state if profile else None),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def _issue_session_and_tokens(
    db: Session,
    user: User,
    request: Request,
    response: Response,
) -> Dict[str, Any]:
    refresh_raw, jti, refresh_hash, expires_at = create_refresh_token(user.id, user.email, user.role)
    access_token = create_access_token(user.id, user.email, user.role, jti)

    session = UserSession(
        user_id=user.id,
        jti=jti,
        refresh_token_hash=refresh_hash,
        user_agent=(request.headers.get("user-agent") or "")[:512],
        ip_address=_extract_client_ip(request),
        device_type=_detect_device_type(request),
        is_revoked=False,
        expires_at=expires_at,
        last_used_at=_utcnow(),
    )
    user.last_login_at = _utcnow()
    db.add(session)
    db.commit()
    db.refresh(user)

    _set_auth_cookies(response, request, access_token, refresh_raw)

    return {
        "success": True,
        "access_token": access_token,
        "refresh_token": refresh_raw,
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": _serialize_user(user),
    }


def _extract_access_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.cookies.get(ACCESS_TOKEN_COOKIE)


def _extract_refresh_token(request: Request, body_token: Optional[str] = None) -> Optional[str]:
    if body_token and body_token.strip():
        return body_token.strip()
    return request.cookies.get(REFRESH_TOKEN_COOKIE)


def _get_authenticated_user(request: Request, db: Session) -> tuple[User, str]:
    token = _extract_access_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required. Please sign in.")
    try:
        payload = decode_jwt(token, expected_type="access")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session expired. Please refresh your session.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid authentication token.")

    user_id = int(payload.get("sub", 0))
    session_jti = payload.get("sid", "")

    session = db.execute(
        select(UserSession).where(
            UserSession.jti == session_jti,
            UserSession.user_id == user_id,
            UserSession.is_revoked.is_(False),
        )
    ).scalar_one_or_none()
    if not session or session.expires_at < _utcnow():
        raise HTTPException(status_code=401, detail="Session has been revoked or expired.")

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User account is inactive or not found.")

    session.last_used_at = _utcnow()
    db.commit()
    return user, session_jti


def _build_verification_email(full_name: str, raw_token: str, base_url: str) -> tuple[str, str, str]:
    verify_url = f"{base_url}/frontend/verify-email.html?token={raw_token}"
    subject = "Verify your APDASETU account email"
    text_body = (
        f"Hello {full_name},\n\n"
        f"Welcome to APDASETU! Please verify your email address by opening this link:\n"
        f"{verify_url}\n\n"
        f"This link expires in {EMAIL_VERIFY_EXPIRE_HOURS} hours.\n"
        f"If you did not create this account, you can safely ignore this email."
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;border:1px solid #e2e8f0;border-radius:12px;">
      <h2 style="color:#0b2341;margin-top:0;">APDASETU Email Verification</h2>
      <p>Hello <strong>{full_name}</strong>,</p>
      <p>Please verify your email address to complete your APDASETU registration:</p>
      <p style="margin:24px 0;">
        <a href="{verify_url}" style="background:#1677ff;color:#fff;padding:12px 22px;border-radius:8px;text-decoration:none;font-weight:700;">Verify Email Address</a>
      </p>
      <p style="font-size:12px;color:#64748b;">Or paste this URL into your browser:<br>{verify_url}</p>
      <p style="font-size:12px;color:#64748b;">Expires in {EMAIL_VERIFY_EXPIRE_HOURS} hours.</p>
    </div>
    """
    return subject, text_body, html_body


def _build_reset_email(full_name: str, raw_token: str, base_url: str) -> tuple[str, str, str]:
    reset_url = f"{base_url}/frontend/reset-password.html?token={raw_token}"
    subject = "Reset your APDASETU password"
    text_body = (
        f"Hello {full_name},\n\n"
        f"We received a request to reset your APDASETU password. Open this link to set a new password:\n"
        f"{reset_url}\n\n"
        f"This link expires in {PASSWORD_RESET_EXPIRE_MINUTES} minutes.\n"
        f"If you did not request a password reset, please ignore this email."
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;border:1px solid #e2e8f0;border-radius:12px;">
      <h2 style="color:#0b2341;margin-top:0;">APDASETU Password Reset</h2>
      <p>Hello <strong>{full_name}</strong>,</p>
      <p>Click the button below to reset your password:</p>
      <p style="margin:24px 0;">
        <a href="{reset_url}" style="background:#dc2626;color:#fff;padding:12px 22px;border-radius:8px;text-decoration:none;font-weight:700;">Reset Password</a>
      </p>
      <p style="font-size:12px;color:#64748b;">Or paste this URL into your browser:<br>{reset_url}</p>
      <p style="font-size:12px;color:#64748b;">Expires in {PASSWORD_RESET_EXPIRE_MINUTES} minutes.</p>
    </div>
    """
    return subject, text_body, html_body


# =========================================================
# REQUEST SCHEMAS
# =========================================================

class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    email: str
    mobile_number: str = Field(..., min_length=7, max_length=30)
    password: str
    confirm_password: str


class EmailLoginRequest(BaseModel):
    email: str
    password: str


class GoogleAuthRequest(BaseModel):
    credential: str = Field(..., min_length=20)


class RefreshRequest(BaseModel):
    refresh_token: Optional[str] = None


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=10)


class ResendVerificationRequest(BaseModel):
    email: str


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=10)
    new_password: str
    confirm_password: str


# =========================================================
# STATUS & PUBLIC CONFIG
# =========================================================

@router.get("/status")
def auth_status():
    return {
        "service": "APDASETU Auth v2",
        "database": check_auth_db_health(),
        "google_oauth_enabled": bool(get_google_client_id()),
        "smtp_configured": all([
            os.getenv("SMTP_HOST"),
            os.getenv("SMTP_USER"),
            os.getenv("SMTP_PASSWORD"),
        ]),
    }


@router.get("/google/config")
def google_oauth_config():
    """Return ONLY the public Google OAuth Client ID (never any Client Secret)."""
    client_id = get_google_client_id()
    return {
        "enabled": bool(client_id),
        "client_id": client_id,
    }


# =========================================================
# REGISTRATION & EMAIL VERIFICATION
# =========================================================

@router.post("/register", status_code=201)
def register_user(
    data: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_auth_db),
):
    full_name = data.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(status_code=400, detail="Full name must be at least 2 characters.")

    email = _normalize_email(data.email)
    mobile = data.mobile_number.strip()
    if not _PHONE_RE.match(mobile):
        raise HTTPException(status_code=400, detail="Please enter a valid mobile number.")

    if data.password != data.confirm_password:
        raise HTTPException(status_code=400, detail="Password and Confirm Password do not match.")
    _validate_password_strength(data.password)

    existing = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=409,
            detail="An account with this email address is already registered. Please sign in instead.",
        )

    user = User(
        full_name=full_name,
        email=email,
        mobile_number=mobile,
        password_hash=hash_password(data.password),
        role="CITIZEN",
        auth_provider="email",
        is_email_verified=False,
        is_active=True,
    )
    user.profile = UserProfile(
        display_name=full_name,
        preferred_language="hinglish",
    )

    raw_verify_token, verify_token_hash = generate_opaque_token()
    verification = EmailVerificationToken(
        user=user,
        token_hash=verify_token_hash,
        expires_at=_utcnow() + timedelta(hours=EMAIL_VERIFY_EXPIRE_HOURS),
    )

    try:
        db.add(user)
        db.add(verification)
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email address is already registered.")

    subject, text_body, html_body = _build_verification_email(full_name, raw_verify_token, get_public_app_url())
    email_sent, email_note = send_auth_email(email, subject, text_body, html_body)

    session_payload = _issue_session_and_tokens(db, user, request, response)
    session_payload["message"] = (
        "Registration successful! Please check your email to verify your account."
        if email_sent
        else "Registration successful! Verification email queued (SMTP not configured on server)."
    )
    session_payload["verification_email_sent"] = email_sent
    if not email_sent and os.getenv("AUTH_DEBUG_TOKENS", "").lower() in {"1", "true"}:
        session_payload["dev_verification_token"] = raw_verify_token
    if not email_sent:
        session_payload["email_note"] = email_note
    return session_payload


@router.post("/verify-email")
def verify_email_post(data: VerifyEmailRequest, db: Session = Depends(get_auth_db)):
    return _consume_verification_token(data.token.strip(), db)


@router.get("/verify-email")
def verify_email_get(token: str = Query(..., min_length=10), db: Session = Depends(get_auth_db)):
    return _consume_verification_token(token.strip(), db)


def _consume_verification_token(raw_token: str, db: Session) -> Dict[str, Any]:
    token_hash = hash_token(raw_token)
    record = db.execute(
        select(EmailVerificationToken).where(EmailVerificationToken.token_hash == token_hash)
    ).scalar_one_or_none()

    if not record:
        raise HTTPException(status_code=400, detail="Invalid email verification token.")
    if record.used_at is not None:
        return {"success": True, "message": "Email address is already verified."}
    if record.expires_at < _utcnow():
        raise HTTPException(status_code=400, detail="Verification link has expired. Please request a new one.")

    user = db.get(User, record.user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Associated user account not found.")

    record.used_at = _utcnow()
    user.is_email_verified = True
    db.commit()
    return {
        "success": True,
        "message": "Email verified successfully! Your APDASETU account is now verified.",
        "email": user.email,
    }


@router.post("/resend-verification")
def resend_verification(data: ResendVerificationRequest, db: Session = Depends(get_auth_db)):
    email = _normalize_email(data.email)
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    # Avoid leaking account existence for non-registered emails
    if not user or user.is_email_verified:
        return {
            "success": True,
            "message": "If an unverified account exists for this email, a new verification link has been sent.",
        }

    raw_token, token_hash = generate_opaque_token()
    db.add(EmailVerificationToken(
        user_id=user.id,
        token_hash=token_hash,
        expires_at=_utcnow() + timedelta(hours=EMAIL_VERIFY_EXPIRE_HOURS),
    ))
    db.commit()

    subject, text_body, html_body = _build_verification_email(user.full_name, raw_token, get_public_app_url())
    email_sent, _ = send_auth_email(user.email, subject, text_body, html_body)
    resp: Dict[str, Any] = {
        "success": True,
        "message": "If an unverified account exists for this email, a new verification link has been sent.",
        "verification_email_sent": email_sent,
    }
    if not email_sent and os.getenv("AUTH_DEBUG_TOKENS", "").lower() in {"1", "true"}:
        resp["dev_verification_token"] = raw_token
    return resp


# =========================================================
# LOGIN, GOOGLE SIGN-IN, REFRESH, ME, LOGOUT
# =========================================================

@router.post("/login")
def login_email(
    data: EmailLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_auth_db),
):
    email = _normalize_email(data.email)
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=401, detail="Invalid email address or password.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account has been deactivated.")
    if not user.password_hash:
        raise HTTPException(
            status_code=400,
            detail="This account uses Google Sign-In. Please continue with Google or use Forgot Password to set a password.",
        )
    if not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email address or password.")

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(data.password)

    return _issue_session_and_tokens(db, user, request, response)


@router.post("/google")
def login_with_google(
    data: GoogleAuthRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_auth_db),
):
    try:
        info = verify_google_id_token(data.credential)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=f"Google Sign-In verification failed: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid Google ID token: {exc}")

    google_sub = str(info["sub"])
    email = str(info["email"]).strip().lower()
    email_verified = bool(info.get("email_verified", False))
    name = str(info.get("name") or email.split("@")[0]).strip()[:150]
    picture_url = info.get("picture")

    google_acc = db.execute(
        select(GoogleAccount).where(GoogleAccount.google_sub == google_sub)
    ).scalar_one_or_none()

    if google_acc:
        user = db.get(User, google_acc.user_id)
        if not user or not user.is_active:
            raise HTTPException(status_code=403, detail="Linked user account is inactive.")
        google_acc.email = email
        google_acc.email_verified = email_verified
        google_acc.name = name
        google_acc.picture_url = picture_url
        if user.profile and picture_url and not user.profile.avatar_url:
            user.profile.avatar_url = picture_url
        if email_verified and not user.is_email_verified:
            user.is_email_verified = True
        db.commit()
        return _issue_session_and_tokens(db, user, request, response)

    # Link existing email user if already registered with same verified email
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    is_new_user = False
    if not user:
        is_new_user = True
        user = User(
            full_name=name,
            email=email,
            mobile_number=None,
            password_hash=None,
            role="CITIZEN",
            auth_provider="google",
            is_email_verified=email_verified,
            is_active=True,
        )
        user.profile = UserProfile(
            display_name=name,
            avatar_url=picture_url,
            preferred_language="hinglish",
        )
        db.add(user)
        db.flush()
    else:
        if not user.is_active:
            raise HTTPException(status_code=403, detail="This account has been deactivated.")
        if email_verified:
            user.is_email_verified = True
        if user.profile and picture_url and not user.profile.avatar_url:
            user.profile.avatar_url = picture_url

    db.add(GoogleAccount(
        user_id=user.id,
        google_sub=google_sub,
        email=email,
        email_verified=email_verified,
        name=name,
        picture_url=picture_url,
    ))
    db.commit()
    db.refresh(user)

    payload = _issue_session_and_tokens(db, user, request, response)
    payload["is_new_user"] = is_new_user
    return payload


@router.post("/refresh")
def refresh_session(
    request: Request,
    response: Response,
    data: Optional[RefreshRequest] = None,
    db: Session = Depends(get_auth_db),
):
    raw_refresh = _extract_refresh_token(request, data.refresh_token if data else None)
    if not raw_refresh:
        raise HTTPException(status_code=401, detail="Refresh token missing. Please sign in again.")

    try:
        payload = decode_jwt(raw_refresh, expected_type="refresh")
    except jwt.ExpiredSignatureError:
        _clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="Session expired. Please sign in again.")
    except jwt.InvalidTokenError:
        _clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="Invalid refresh token.")

    jti = payload.get("jti", "")
    user_id = int(payload.get("sub", 0))
    presented_hash = hash_token(raw_refresh)

    session = db.execute(
        select(UserSession).where(
            UserSession.jti == jti,
            UserSession.user_id == user_id,
            UserSession.refresh_token_hash == presented_hash,
            UserSession.is_revoked.is_(False),
        )
    ).scalar_one_or_none()

    if not session or session.expires_at < _utcnow():
        _clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="Session revoked or expired. Please sign in again.")

    user = db.get(User, user_id)
    if not user or not user.is_active:
        _clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="User account is inactive.")

    access_token = create_access_token(user.id, user.email, user.role, session.jti)
    session.last_used_at = _utcnow()
    db.commit()

    _set_auth_cookies(response, request, access_token, raw_refresh)
    return {
        "success": True,
        "access_token": access_token,
        "refresh_token": raw_refresh,
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": _serialize_user(user),
    }


@router.get("/me")
def get_current_user_profile(request: Request, db: Session = Depends(get_auth_db)):
    user, session_jti = _get_authenticated_user(request, db)
    return {
        "success": True,
        "session_id": session_jti,
        "user": _serialize_user(user),
    }


@router.post("/logout")
def logout_user(
    request: Request,
    response: Response,
    data: Optional[LogoutRequest] = None,
    db: Session = Depends(get_auth_db),
):
    revoked = False

    # Attempt to revoke session from access token or refresh token
    access_tok = _extract_access_token(request)
    if access_tok:
        try:
            payload = decode_jwt(access_tok, expected_type="access")
            sid = payload.get("sid")
            if sid:
                sess = db.execute(select(UserSession).where(UserSession.jti == sid)).scalar_one_or_none()
                if sess:
                    sess.is_revoked = True
                    revoked = True
        except Exception:
            pass

    refresh_tok = _extract_refresh_token(request, data.refresh_token if data else None)
    if refresh_tok:
        try:
            payload = decode_jwt(refresh_tok, expected_type="refresh")
            jti = payload.get("jti")
            if jti:
                sess = db.execute(select(UserSession).where(UserSession.jti == jti)).scalar_one_or_none()
                if sess:
                    sess.is_revoked = True
                    revoked = True
        except Exception:
            pass

    if revoked:
        db.commit()

    _clear_auth_cookies(response)
    return {"success": True, "message": "Logged out successfully."}


# =========================================================
# FORGOT PASSWORD & RESET PASSWORD
# =========================================================

@router.post("/forgot-password")
def forgot_password(data: ForgotPasswordRequest, db: Session = Depends(get_auth_db)):
    email = _normalize_email(data.email)
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()

    generic_msg = "If an account exists with this email address, a password reset link has been sent."
    if not user or not user.is_active:
        return {"success": True, "message": generic_msg}

    raw_token, token_hash = generate_opaque_token()
    db.add(PasswordResetToken(
        user_id=user.id,
        token_hash=token_hash,
        expires_at=_utcnow() + timedelta(minutes=PASSWORD_RESET_EXPIRE_MINUTES),
    ))
    db.commit()

    subject, text_body, html_body = _build_reset_email(user.full_name, raw_token, get_public_app_url())
    email_sent, _ = send_auth_email(user.email, subject, text_body, html_body)

    resp: Dict[str, Any] = {
        "success": True,
        "message": generic_msg,
        "reset_email_sent": email_sent,
    }
    if not email_sent and os.getenv("AUTH_DEBUG_TOKENS", "").lower() in {"1", "true"}:
        resp["dev_reset_token"] = raw_token
    return resp


@router.post("/reset-password")
def reset_password(data: ResetPasswordRequest, db: Session = Depends(get_auth_db)):
    if data.new_password != data.confirm_password:
        raise HTTPException(status_code=400, detail="New password and Confirm Password do not match.")
    _validate_password_strength(data.new_password)

    token_hash = hash_token(data.token.strip())
    record = db.execute(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
    ).scalar_one_or_none()

    if not record or record.used_at is not None:
        raise HTTPException(status_code=400, detail="Invalid or already-used password reset token.")
    if record.expires_at < _utcnow():
        raise HTTPException(status_code=400, detail="Password reset token has expired. Please request a new one.")

    user = db.get(User, record.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=404, detail="User account not found.")

    user.password_hash = hash_password(data.new_password)
    record.used_at = _utcnow()

    # Revoke all active sessions so stolen tokens cannot remain valid after password reset
    active_sessions = db.execute(
        select(UserSession).where(UserSession.user_id == user.id, UserSession.is_revoked.is_(False))
    ).scalars().all()
    for sess in active_sessions:
        sess.is_revoked = True

    db.commit()
    return {
        "success": True,
        "message": "Password reset successfully! Please sign in with your new password.",
    }
