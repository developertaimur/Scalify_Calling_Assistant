from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from scalify_calling.config import Settings
from scalify_calling.models import ApiSession, UserAccount
from scalify_calling.timeutil import utcnow


def hash_password(password: str, secret: str) -> str:
    material = f"{secret}:{password}".encode()
    return hashlib.sha256(material).hexdigest()


def verify_password(password: str, secret: str, password_hash: str) -> bool:
    return hmac.compare_digest(hash_password(password, secret), password_hash)


def ensure_default_admin(session: Session, settings: Settings) -> None:
    if not settings.default_admin_password:
        return
    existing = session.scalar(
        select(UserAccount).where(UserAccount.username == settings.default_admin_username)
    )
    if existing is not None:
        return
    secret = settings.session_secret or "dev-only-change-me"
    session.add(
        UserAccount(
            username=settings.default_admin_username,
            password_hash=hash_password(settings.default_admin_password, secret),
            role="admin",
            active=True,
            created_at=utcnow(),
        )
    )
    session.commit()


def login(session: Session, settings: Settings, username: str, password: str) -> ApiSession | None:
    user = session.scalar(select(UserAccount).where(UserAccount.username == username))
    if user is None or not user.active:
        return None
    secret = settings.session_secret or "dev-only-change-me"
    if not verify_password(password, secret, user.password_hash):
        return None
    token = secrets.token_urlsafe(32)
    row = ApiSession(
        token=token,
        user_id=user.id,
        expires_at=utcnow() + timedelta(hours=12),
        created_at=utcnow(),
    )
    session.add(row)
    session.commit()
    return row


def logout(session: Session, token: str | None) -> None:
    if not token:
        return
    row = session.scalar(select(ApiSession).where(ApiSession.token == token))
    if row is not None:
        session.delete(row)
        session.commit()


def update_availability(session: Session, user: UserAccount, data: dict) -> UserAccount:
    if "available" in data and data["available"] is not None:
        user.available = bool(data["available"])
    if "working_hours_start" in data and data["working_hours_start"] is not None:
        user.working_hours_start = int(data["working_hours_start"])
    if "working_hours_end" in data and data["working_hours_end"] is not None:
        user.working_hours_end = int(data["working_hours_end"])
    if "timezone_name" in data and data["timezone_name"]:
        from scalify_calling.timeutil import validate_timezone

        user.timezone_name = validate_timezone(str(data["timezone_name"])) or user.timezone_name
    session.commit()
    return user
