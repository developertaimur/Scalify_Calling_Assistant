"""FastAPI request dependencies."""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from scalify_calling.config import Settings
from scalify_calling.models import ApiSession, UserAccount
from scalify_calling.timeutil import as_utc, utcnow


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Generator[Session, None, None]:
    session: Session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_gateway(request: Request):
    return request.app.state.gateway


def optional_user(
    request: Request,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserAccount | None:
    token = request.headers.get("X-Session-Token") or request.cookies.get("scalify_session")
    if not token:
        return None
    row = session.query(ApiSession).filter(ApiSession.token == token).one_or_none()
    expires = as_utc(row.expires_at) if row is not None else None
    if row is None or expires is None or expires < utcnow():
        return None
    user = session.get(UserAccount, row.user_id)
    if user is None or not user.active:
        return None
    return user


def require_api_access(
    request: Request,
    user: UserAccount | None = Depends(optional_user),
    settings: Settings = Depends(get_settings),
) -> UserAccount | None:
    if not settings.require_auth_for_api:
        return user
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user
