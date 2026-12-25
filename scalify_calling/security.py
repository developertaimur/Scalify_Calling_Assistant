"""CSRF checks for browser forms. The Retell webhook is authenticated by signature."""

from __future__ import annotations

import secrets
from urllib.parse import urlparse

from fastapi import HTTPException, Request
from starlette.datastructures import FormData

from scalify_calling.config import Settings

CSRF_COOKIE = "scalify_csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_token_for(request: Request) -> str:
    existing = request.cookies.get(CSRF_COOKIE)
    if existing:
        return existing
    token = new_csrf_token()
    request.state.new_csrf = token
    return token


def apply_csrf_cookie(request: Request, response, settings: Settings):  # type: ignore[no-untyped-def]
    token = getattr(request.state, "new_csrf", None)
    if not token:
        return response
    response.set_cookie(
        CSRF_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=settings.app_env == "production",
        max_age=60 * 60 * 12,
        path="/",
    )
    return response


def _host_allowed(settings: Settings, host: str | None) -> bool:
    if not host:
        return False
    return host.lower() in {item.lower() for item in settings.allowed_hosts}


def _url_allowed(settings: Settings, value: str) -> bool:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"}:
        return False
    return _host_allowed(settings, parsed.hostname)


async def require_csrf(request: Request) -> FormData:
    if request.method in SAFE_METHODS:
        return FormData()
    settings: Settings = request.app.state.settings
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    if origin and not _url_allowed(settings, origin):
        raise HTTPException(status_code=403, detail="Cross-site request blocked.")
    if referer and not _url_allowed(settings, referer):
        raise HTTPException(status_code=403, detail="Cross-site request blocked.")
    host_header = request.headers.get("host", "")
    host_name = host_header.split(":")[0]
    if not origin and not referer and not _host_allowed(settings, host_name):
        raise HTTPException(status_code=403, detail="Request host is not allowed.")
    form = await request.form()
    cookie = request.cookies.get(CSRF_COOKIE)
    submitted = str(form.get("csrf_token") or "")
    if not cookie or not submitted or not secrets.compare_digest(submitted, cookie):
        raise HTTPException(status_code=403, detail="The form token did not match. Reload the page and try again.")
    return form
