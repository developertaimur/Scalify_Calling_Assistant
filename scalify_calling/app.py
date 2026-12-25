"""FastAPI application for the Scalify Agency calling dashboard."""

from __future__ import annotations

import json
import logging
import re
import uuid
from contextlib import contextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from starlette.datastructures import FormData

from scalify_calling.call_service import (
    initiate_live_call,
    live_call_blockers,
    new_client_token,
    reconcile_attempt,
    refresh_attempt,
    release_reviewed_attempt,
    simulate_call,
)
from scalify_calling.config import PROJECT_ROOT, Settings, load_settings
from scalify_calling.constants import (
    LEAD_STATUSES,
    PERMISSIONS,
    SERVICES,
    SIMULATION_SCENARIOS,
)
from scalify_calling.csv_import import (
    batch_mapping,
    commit_import,
    csv_headers,
    load_batch_file,
    parse_mapping,
    preview_import,
    read_csv_text,
    sanitize_filename,
    suggest_mapping,
)
from scalify_calling.api.tools import router as tools_router
from scalify_calling.api.v1 import router as api_v1_router
from scalify_calling.db import create_db_engine, create_session_factory, init_db, sqlite_status
from scalify_calling.services.auth_service import ensure_default_admin
from scalify_calling.lead_service import (
    LeadValidationError,
    create_lead,
    form_defaults,
    parse_lead_form,
    update_lead,
    values_from_form,
)
from scalify_calling.metrics import dashboard_metrics, search_calls, search_leads
from scalify_calling.models import CallAttempt, ImportBatch, Lead
from scalify_calling.phones import region_choices
from scalify_calling.retell_gateway import RetellGateway, build_dynamic_variables
from scalify_calling.security import require_csrf
from scalify_calling.ui import duration_label, render, service_label
from scalify_calling.webhook_service import WebhookRejected, accept_webhook

logger = logging.getLogger("scalify_calling")
_TOKEN = re.compile(r"^[a-f0-9]{32}$")
EXAMPLE_CSV = PROJECT_ROOT / "examples" / "fictional_leads.csv"


class RedactFilter(logging.Filter):
    def __init__(self, secret: str) -> None:
        super().__init__()
        self._secret = secret

    def filter(self, record: logging.LogRecord) -> bool:
        if self._secret and self._secret in record.getMessage():
            record.msg = record.getMessage().replace(self._secret, "[redacted]")
            record.args = ()
        return True


def create_app(settings: Settings | None = None, gateway: object | None = None) -> FastAPI:
    settings = settings or load_settings()
    if settings.app_env == "production" and not settings.require_auth_for_api:
        raise RuntimeError(
            "Refusing to start: APP_ENV=production requires REQUIRE_AUTH_FOR_API=true "
            "(or AUTH_REQUIRED=true). Local development may leave auth off."
        )
    if settings.app_env == "production" and settings.host not in {"127.0.0.1", "localhost"}:
        if not settings.require_auth_for_api:
            raise RuntimeError("Non-localhost production bind requires API authentication.")
    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    init_db(engine, session_factory)
    with session_factory() as session:
        ensure_default_admin(session, settings)
    show_openapi = settings.app_env in {"development", "test"}
    docs = "/docs" if show_openapi else None
    openapi = "/openapi.json" if show_openapi else None
    app = FastAPI(
        title="Scalify Agency",
        docs_url=docs,
        redoc_url="/redoc" if show_openapi else None,
        openapi_url=openapi,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.gateway = gateway or RetellGateway(settings)
    static_dir = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    from scalify_calling.api.dashboard_routes import router as dashboard_router
    from scalify_calling.api.knowledge_review_routes import router as knowledge_review_router
    from fastapi.middleware.cors import CORSMiddleware

    from scalify_calling.api.custom_llm_ws import router as custom_llm_ws_router

    app.include_router(api_v1_router)
    app.include_router(dashboard_router)
    app.include_router(knowledge_review_router)
    app.include_router(tools_router)
    app.include_router(custom_llm_ws_router)
    origins = [settings.frontend_origin] if settings.frontend_origin else []
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Session-Token"],
        )
    _register_routes(app)
    if settings.retell_api_key:
        logger.addFilter(RedactFilter(settings.retell_api_key))
    if settings.glm_api_key:
        logger.addFilter(RedactFilter(settings.glm_api_key))
    logger.info(
        "Dashboard ready dry_run=%s glm_live_enabled=%s",
        settings.dry_run,
        settings.glm_live_enabled,
    )
    return app


@contextmanager
def use_session(request: Request):
    session: Session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def _register_routes(app: FastAPI) -> None:
    @app.middleware("http")
    async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "style-src 'self'; "
            "script-src 'self'; "
            "img-src 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'"
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):  # type: ignore[no-untyped-def]
        if request.url.path.startswith("/api/") or request.url.path == "/health":
            return JSONResponse({"message": str(exc.detail)}, status_code=exc.status_code)
        return render(
            request,
            "error.html",
            {"status_code": exc.status_code, "message": str(exc.detail)},
            status_code=exc.status_code,
        )

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # type: ignore[no-untyped-def]
        if isinstance(exc, HTTPException):
            return await http_error(request, exc)
        logger.error("Request failed on %s (%s)", request.url.path, type(exc).__name__)
        if request.url.path.startswith("/api/"):
            return JSONResponse({"message": "Internal Server Error"}, status_code=500)
        return render(
            request,
            "error.html",
            {"status_code": 500, "message": "The dashboard hit an unexpected error."},
            status_code=500,
        )

    @app.get("/health")
    def health() -> JSONResponse:
        status = sqlite_status(app.state.engine)
        database_ok = (
            status["foreign_keys"] == 1
            and status["journal_mode"] == "wal"
            and int(status["busy_timeout"] or 0) >= 5000
        )
        body = {
            "status": "ok" if database_ok else "degraded",
            "dry_run": app.state.settings.dry_run,
            "mode": "simulation" if app.state.settings.dry_run else "live_test",
        }
        return JSONResponse(body, status_code=200 if database_ok else 500)

    @app.get("/")
    def dashboard(request: Request):
        with use_session(request) as session:
            metrics = dashboard_metrics(session)
            return render(request, "dashboard.html", {"metrics": metrics, "filters": _lead_filters(request)})

    @app.get("/api-explorer")
    def api_explorer(request: Request):
        return render(request, "api_explorer.html", {})

    @app.get("/leads")
    def leads(request: Request):
        filters = _lead_filters(request)
        with use_session(request) as session:
            rows = search_leads(session, filters)
            return render(
                request,
                "leads.html",
                {
                    "leads": rows,
                    "filters": filters,
                    "services": SERVICES,
                    "statuses": LEAD_STATUSES,
                    "permissions": PERMISSIONS,
                },
            )

    @app.get("/leads/new")
    def new_lead(request: Request):
        return render(request, "lead_form.html", _form_context(None))

    @app.post("/leads")
    def create_lead_route(request: Request, form: FormData = Depends(require_csrf)):
        with use_session(request) as session:
            try:
                lead = create_lead(session, parse_lead_form(form))
            except LeadValidationError as exc:
                return render(
                    request,
                    "lead_form.html",
                    _form_context(None, values_from_form(form), exc.errors),
                    status_code=400,
                )
            return RedirectResponse(f"/leads/{lead.id}?notice=saved", status_code=303)

    @app.get("/leads/{lead_id}")
    def lead_detail(request: Request, lead_id: int):
        with use_session(request) as session:
            lead = session.get(Lead, lead_id)
            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found.")
            calls = list(
                session.scalars(
                    select(CallAttempt)
                    .where(CallAttempt.lead_id == lead.id)
                    .order_by(CallAttempt.created_at.desc())
                )
            )
            blockers = live_call_blockers(request.app.state.settings, lead, session)
            variables = build_dynamic_variables(lead)
            variables["service_needed"] = service_label(lead.service_needed)
            page_error = ""
            if request.query_params.get("error") == "simulate":
                page_error = "The simulation was not saved. Reload the page and choose a scenario."
            return render(
                request,
                "lead_detail.html",
                {
                    "lead": lead,
                    "calls": calls,
                    "blockers": blockers,
                    "scenarios": SIMULATION_SCENARIOS,
                    "simulate_token": new_client_token(),
                    "live_token": new_client_token(),
                    "variables": variables,
                    "service_label": service_label(lead.service_needed),
                    "form_error": page_error,
                },
            )

    @app.get("/leads/{lead_id}/edit")
    def edit_lead(request: Request, lead_id: int):
        with use_session(request) as session:
            lead = session.get(Lead, lead_id)
            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found.")
            return render(request, "lead_form.html", _form_context(lead))

    @app.post("/leads/{lead_id}")
    def update_lead_route(request: Request, lead_id: int, form: FormData = Depends(require_csrf)):
        with use_session(request) as session:
            lead = session.get(Lead, lead_id)
            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found.")
            try:
                update_lead(session, lead, parse_lead_form(form))
            except LeadValidationError as exc:
                return render(
                    request,
                    "lead_form.html",
                    _form_context(lead, values_from_form(form), exc.errors),
                    status_code=400,
                )
            return RedirectResponse(f"/leads/{lead.id}?notice=saved", status_code=303)

    @app.post("/leads/{lead_id}/simulate")
    def simulate_route(request: Request, lead_id: int, form: FormData = Depends(require_csrf)):
        with use_session(request) as session:
            lead = session.get(Lead, lead_id)
            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found.")
            result = simulate_call(
                session,
                lead,
                str(form.get("scenario") or ""),
                str(form.get("client_token") or ""),
            )
        if not result.ok or result.attempt_id is None:
            return RedirectResponse(f"/leads/{lead_id}?error=simulate", status_code=303)
        return RedirectResponse(f"/calls/{result.attempt_id}?notice=simulated", status_code=303)

    @app.post("/leads/{lead_id}/call")
    def call_route(request: Request, lead_id: int, form: FormData = Depends(require_csrf)):
        result = initiate_live_call(
            session_factory=request.app.state.session_factory,
            settings=request.app.state.settings,
            gateway=request.app.state.gateway,
            lead_id=lead_id,
            client_token=str(form.get("client_token") or ""),
            confirm_paid=str(form.get("confirm_paid") or "") == "yes",
            use_glm_test=str(form.get("use_glm_test") or "") in {"1", "true", "yes", "on"},
        )
        if result.duplicate and result.attempt_id is not None:
            return RedirectResponse(f"/calls/{result.attempt_id}", status_code=303)
        if result.attempt_id is not None and (
            result.ok or result.error_code not in {None, "blocked", "confirm", "token", "route", "missing"}
        ):
            suffix = "?notice=placed" if result.ok else ""
            return RedirectResponse(f"/calls/{result.attempt_id}{suffix}", status_code=303)
        with use_session(request) as session:
            lead = session.get(Lead, lead_id)
            if lead is None:
                raise HTTPException(status_code=404, detail="Lead not found.")
            calls = list(session.scalars(select(CallAttempt).where(CallAttempt.lead_id == lead.id)))
            blockers = live_call_blockers(request.app.state.settings, lead, session)
            return render(
                request,
                "lead_detail.html",
                {
                    "lead": lead,
                    "calls": calls,
                    "blockers": blockers,
                    "scenarios": SIMULATION_SCENARIOS,
                    "simulate_token": new_client_token(),
                    "live_token": new_client_token(),
                    "variables": build_dynamic_variables(lead),
                    "service_label": service_label(lead.service_needed),
                    "form_error": result.error_message or "The live test call was not placed.",
                },
                status_code=400,
            )

    @app.get("/calls")
    def calls(request: Request):
        mode = request.query_params.get("mode", "").strip()
        if mode not in {"", "simulation", "live"}:
            mode = ""
        with use_session(request) as session:
            rows = search_calls(session, mode=mode)
            return render(request, "calls.html", {"calls": rows, "mode": mode, "duration_label": duration_label})

    @app.get("/calls/{attempt_id}")
    def call_detail(request: Request, attempt_id: int):
        with use_session(request) as session:
            attempt = session.scalar(
                select(CallAttempt)
                .options(joinedload(CallAttempt.lead))
                .where(CallAttempt.id == attempt_id)
            )
            if attempt is None:
                raise HTTPException(status_code=404, detail="Call not found.")
            return render(
                request,
                "call_detail.html",
                {"attempt": attempt, "duration_label": duration_label, "service_label": service_label(attempt.service_requested)},
            )

    @app.post("/calls/{attempt_id}/refresh")
    def refresh_route(request: Request, attempt_id: int, form: FormData = Depends(require_csrf)):
        del form
        result = refresh_attempt(
            session_factory=request.app.state.session_factory,
            settings=request.app.state.settings,
            gateway=request.app.state.gateway,
            attempt_id=attempt_id,
        )
        if result.ok:
            return RedirectResponse(f"/calls/{attempt_id}?notice=refreshed", status_code=303)
        return _call_with_error(request, attempt_id, result.error_message or "Refresh failed.")

    @app.post("/calls/{attempt_id}/reconcile")
    def reconcile_route(request: Request, attempt_id: int, form: FormData = Depends(require_csrf)):
        del form
        result = reconcile_attempt(
            session_factory=request.app.state.session_factory,
            settings=request.app.state.settings,
            gateway=request.app.state.gateway,
            attempt_id=attempt_id,
        )
        if result.ok:
            return RedirectResponse(f"/calls/{attempt_id}?notice=reconciled", status_code=303)
        return _call_with_error(request, attempt_id, result.error_message or "Reconciliation did not complete.")

    @app.post("/calls/{attempt_id}/release")
    def release_route(request: Request, attempt_id: int, form: FormData = Depends(require_csrf)):
        with use_session(request) as session:
            attempt = session.get(CallAttempt, attempt_id)
            if attempt is None:
                raise HTTPException(status_code=404, detail="Call not found.")
            result = release_reviewed_attempt(
                session,
                attempt,
                str(form.get("confirm_absent") or "") == "yes",
            )
        if result.ok:
            return RedirectResponse(f"/calls/{attempt_id}?notice=released", status_code=303)
        return _call_with_error(request, attempt_id, result.error_message or "The attempt was not released.")

    @app.get("/import")
    def import_form(request: Request):
        return render(request, "import_upload.html", {})

    @app.post("/import")
    async def import_upload(request: Request, form: FormData = Depends(require_csrf)):
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            return render(request, "import_upload.html", {"form_error": "Choose a CSV file."}, status_code=400)
        filename = sanitize_filename(getattr(upload, "filename", "") or "")
        if not filename.lower().endswith(".csv"):
            return render(request, "import_upload.html", {"form_error": "Upload a .csv file."}, status_code=400)
        payload = await upload.read(request.app.state.settings.max_upload_bytes + 1)
        if len(payload) > request.app.state.settings.max_upload_bytes:
            return render(
                request,
                "import_upload.html",
                {"form_error": "The CSV is larger than 1 MB."},
                status_code=400,
            )
        try:
            text = read_csv_text(payload)
            headers = csv_headers(text)
        except ValueError as exc:
            return render(request, "import_upload.html", {"form_error": str(exc)}, status_code=400)
        token = uuid.uuid4().hex
        path = _upload_path(request.app.state.settings, token)
        path.write_bytes(payload)
        with use_session(request) as session:
            session.add(
                ImportBatch(
                    token=token,
                    original_name=filename,
                    mapping_json=json.dumps(suggest_mapping(headers)),
                    status="uploaded",
                )
            )
            session.commit()
        return RedirectResponse(f"/import/{token}/map", status_code=303)

    @app.post("/import/example")
    def import_example(request: Request, form: FormData = Depends(require_csrf)):
        del form
        payload = EXAMPLE_CSV.read_bytes()
        text = read_csv_text(payload)
        headers = csv_headers(text)
        token = uuid.uuid4().hex
        path = _upload_path(request.app.state.settings, token)
        path.write_bytes(payload)
        with use_session(request) as session:
            session.add(
                ImportBatch(
                    token=token,
                    original_name="fictional_leads.csv",
                    mapping_json=json.dumps(suggest_mapping(headers)),
                    force_example=True,
                    status="uploaded",
                )
            )
            session.commit()
        return RedirectResponse(f"/import/{token}/map", status_code=303)

    @app.get("/import/{token}/map")
    def import_map(request: Request, token: str):
        batch, headers = _batch_headers(request, token)
        with use_session(request):
            return render(
                request,
                "import_map.html",
                {
                    "batch": batch,
                    "headers": headers,
                    "mapping": batch_mapping(batch),
                    "fields": (
                        "name",
                        "phone",
                        "company",
                        "service_needed",
                        "notes",
                        "country",
                        "timezone",
                        "contact_permission",
                        "permission_source",
                        "permission_date",
                        "example_record",
                    ),
                    "regions": region_choices(),
                },
            )

    @app.post("/import/{token}/map")
    def import_map_save(request: Request, token: str, form: FormData = Depends(require_csrf)):
        batch, headers = _batch_headers(request, token)
        try:
            mapping = parse_mapping(form, headers)
        except ValueError as exc:
            return render(
                request,
                "import_map.html",
                {
                    "batch": batch,
                    "headers": headers,
                    "mapping": {
                        field: str(form.get(f"map_{field}") or "")
                        for field in (
                            "name",
                            "phone",
                            "company",
                            "service_needed",
                            "notes",
                            "country",
                            "timezone",
                            "contact_permission",
                            "permission_source",
                            "permission_date",
                            "example_record",
                        )
                    },
                    "fields": (
                        "name",
                        "phone",
                        "company",
                        "service_needed",
                        "notes",
                        "country",
                        "timezone",
                        "contact_permission",
                        "permission_source",
                        "permission_date",
                        "example_record",
                    ),
                    "regions": region_choices(),
                    "form_error": str(exc),
                },
                status_code=400,
            )
        region = str(form.get("default_region") or "").strip().upper()
        with use_session(request) as session:
            stored = session.scalar(select(ImportBatch).where(ImportBatch.token == token))
            if stored is None:
                raise HTTPException(status_code=404, detail="Import not found.")
            stored.mapping_json = json.dumps(mapping)
            stored.default_region = region
            stored.status = "mapped"
            session.commit()
        return RedirectResponse(f"/import/{token}/preview", status_code=303)

    @app.get("/import/{token}/preview")
    def import_preview(request: Request, token: str):
        with use_session(request) as session:
            batch = _batch(session, token)
            text = _batch_text(request, batch)
            preview = preview_import(
                session,
                text,
                batch_mapping(batch),
                batch.default_region,
                force_example=batch.force_example,
                max_rows=request.app.state.settings.max_csv_rows,
            )
            return render(request, "import_preview.html", {"batch": batch, "preview": preview})

    @app.post("/import/{token}/commit")
    def import_commit(request: Request, token: str, form: FormData = Depends(require_csrf)):
        with use_session(request) as session:
            batch = _batch(session, token)
            text = _batch_text(request, batch)
            mapping = batch_mapping(batch)
            preview = preview_import(
                session,
                text,
                mapping,
                batch.default_region,
                force_example=batch.force_example,
                max_rows=request.app.state.settings.max_csv_rows,
            )
            if preview.file_errors or preview.valid_count == 0:
                return render(
                    request,
                    "import_preview.html",
                    {"batch": batch, "preview": preview, "form_error": "No valid rows are ready to import."},
                    status_code=400,
                )
            try:
                counts = commit_import(
                    session,
                    preview,
                    str(form.get("duplicate_policy") or ""),
                    mapping,
                    force_example=batch.force_example,
                )
            except ValueError as exc:
                return render(
                    request,
                    "import_preview.html",
                    {"batch": batch, "preview": preview, "form_error": str(exc)},
                    status_code=400,
                )
            batch.status = "imported"
            session.commit()
        _upload_path(request.app.state.settings, token).unlink(missing_ok=True)
        return RedirectResponse(
            "/leads?notice=imported&created={created}&updated={updated}&skipped={skipped}&invalid={invalid}".format(
                **counts
            ),
            status_code=303,
        )

    @app.post("/api/webhooks/retell")
    async def retell_webhook(request: Request) -> Response:
        # Public to Retell: no dashboard session / Bearer dependency.
        # Auth is Retell x-retell-signature over the raw body only.
        raw = await request.body()
        signature = request.headers.get("x-retell-signature")
        logger.info(
            "retell_webhook received body_bytes=%s has_signature=%s content_type=%s",
            len(raw),
            bool(signature and str(signature).strip()),
            request.headers.get("content-type") or "",
        )
        try:
            status = accept_webhook(
                session_factory=request.app.state.session_factory,
                gateway=request.app.state.gateway,
                raw_body=raw,
                signature=signature,
                settings=request.app.state.settings,
            )
        except WebhookRejected as exc:
            logger.warning(
                "retell_webhook response status=%s reason=%s",
                exc.status_code,
                exc.reason or "rejected",
            )
            return JSONResponse({"message": exc.message}, status_code=exc.status_code)
        return Response(status_code=status)

    @app.post("/api/webhooks/telnyx/messaging")
    async def telnyx_messaging_webhook(request: Request) -> Response:
        # Public to Telnyx: Ed25519 signature over timestamp|raw_body.
        from scalify_calling.services.telnyx_messaging_webhook import (
            TelnyxWebhookRejected,
            accept_telnyx_messaging_webhook,
        )

        raw = await request.body()
        try:
            status = accept_telnyx_messaging_webhook(
                session_factory=request.app.state.session_factory,
                settings=request.app.state.settings,
                raw_body=raw,
                signature=request.headers.get("telnyx-signature-ed25519"),
                timestamp=request.headers.get("telnyx-timestamp"),
            )
        except TelnyxWebhookRejected as exc:
            logger.warning(
                "telnyx_messaging_webhook rejected status=%s reason=%s",
                exc.status_code,
                exc.reason,
            )
            return JSONResponse({"message": exc.message}, status_code=exc.status_code)
        return Response(status_code=status)


def _form_context(lead: Lead | None, values: dict | None = None, errors: list[str] | None = None) -> dict:
    return {
        "lead": lead,
        "values": values or form_defaults(lead),
        "errors": errors or [],
        "services": SERVICES,
        "statuses": LEAD_STATUSES,
        "permissions": PERMISSIONS,
        "regions": region_choices(),
        "timezones": (
            "America/New_York",
            "America/Chicago",
            "America/Denver",
            "America/Los_Angeles",
            "Europe/London",
            "Europe/Paris",
            "Asia/Kuala_Lumpur",
            "Asia/Singapore",
            "Australia/Sydney",
        ),
    }


def _lead_filters(request: Request) -> dict[str, str]:
    filters = {key: request.query_params.get(key, "").strip() for key in ("q", "status", "service", "permission", "dnc", "country", "example")}
    if filters["status"] not in LEAD_STATUSES:
        filters["status"] = ""
    if filters["service"] not in {code for code, _label in SERVICES}:
        filters["service"] = ""
    if filters["permission"] not in PERMISSIONS:
        filters["permission"] = ""
    if filters["dnc"] not in {"yes", "no"}:
        filters["dnc"] = ""
    if filters["example"] not in {"yes", "no"}:
        filters["example"] = ""
    created = request.query_params.get("created", "")
    if created.isdigit():
        filters["created"] = created
        filters["updated"] = request.query_params.get("updated", "0") if request.query_params.get("updated", "").isdigit() else "0"
        filters["skipped"] = request.query_params.get("skipped", "0") if request.query_params.get("skipped", "").isdigit() else "0"
        filters["invalid"] = request.query_params.get("invalid", "0") if request.query_params.get("invalid", "").isdigit() else "0"
    return filters


def _upload_path(settings: Settings, token: str) -> Path:
    if not _TOKEN.match(token):
        raise HTTPException(status_code=404, detail="Import not found.")
    directory = (settings.data_dir / "uploads").resolve()
    directory.mkdir(parents=True, exist_ok=True)
    path = (directory / f"{token}.csv").resolve()
    if path.parent != directory:
        raise HTTPException(status_code=404, detail="Import not found.")
    return path


def _batch(session: Session, token: str) -> ImportBatch:
    if not _TOKEN.match(token):
        raise HTTPException(status_code=404, detail="Import not found.")
    batch = session.scalar(select(ImportBatch).where(ImportBatch.token == token))
    if batch is None:
        raise HTTPException(status_code=404, detail="Import not found.")
    return batch


def _batch_headers(request: Request, token: str) -> tuple[ImportBatch, list[str]]:
    with use_session(request) as session:
        batch = _batch(session, token)
        text = _batch_text(request, batch)
        session.expunge(batch)
        return batch, csv_headers(text)


def _batch_text(request: Request, batch: ImportBatch) -> str:
    path = _upload_path(request.app.state.settings, batch.token)
    try:
        return load_batch_file(path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _call_with_error(request: Request, attempt_id: int, message: str):
    with use_session(request) as session:
        attempt = session.scalar(
            select(CallAttempt).options(joinedload(CallAttempt.lead)).where(CallAttempt.id == attempt_id)
        )
        if attempt is None:
            raise HTTPException(status_code=404, detail="Call not found.")
        return render(
            request,
            "call_detail.html",
            {
                "attempt": attempt,
                "duration_label": duration_label,
                "service_label": service_label(attempt.service_requested),
                "form_error": message,
            },
            status_code=400,
        )
