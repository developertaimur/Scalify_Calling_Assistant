"""Environment configuration. Secret values stay in the local .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

from scalify_calling.phones import normalize_phone

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _csv(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(part.strip() for part in value.split(",") if part.strip())


def resolve_sqlite_url(url: str, root: Path) -> str:
    if not url.startswith("sqlite:///"):
        return url
    raw = url.removeprefix("sqlite:///")
    if raw == ":memory:":
        return url
    path = Path(raw)
    if not path.is_absolute():
        path = (root / path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + path.as_posix()


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    database_url: str = "sqlite:///./data/scalify.db"
    data_dir: Path = PROJECT_ROOT / "data"
    dry_run: bool = True
    retell_api_key: str = ""
    retell_agent_id: str = ""
    retell_from_number: str = ""
    test_allowed_numbers: tuple[str, ...] = ()
    allowed_destination_countries: tuple[str, ...] = ()
    public_base_url: str = ""
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    max_upload_bytes: int = 1_048_576
    max_csv_rows: int = 500
    auth_required: bool = False
    session_secret: str = ""
    default_admin_username: str = "admin"
    default_admin_password: str = ""
    calendar_provider: str = "stub"
    messaging_provider: str = "stub"
    telnyx_api_key: str = ""
    telnyx_messaging_profile_id: str = ""
    telnyx_sms_from_number: str = ""
    telnyx_public_key: str = ""
    # Operator attestation after confirming the From number is SMS-capable in Telnyx.
    telnyx_sms_sender_ready: bool = False
    sms_callback_number: str = "+13472014234"
    meeting_duration_minutes: int = 30
    require_auth_for_api: bool = False
    frontend_origin: str = "http://127.0.0.1:3000"
    analysis_provider: str = "none"
    analysis_api_key: str = ""
    analysis_api_base: str = "https://api.openai.com/v1"
    analysis_model: str = "gpt-4.1-mini"
    # Optional live Custom LLM test path (never the production RETELL_AGENT_ID default).
    glm_live_enabled: bool = False
    glm_api_key: str = ""
    glm_api_base: str = "https://api.z.ai/api/paas/v4/"
    glm_live_model: str = "glm-5.3-flashx"
    glm_reasoning_effort: str = "low"
    retell_glm_test_agent_id: str = ""
    glm_ws_shared_secret: str = ""

    def __repr__(self) -> str:
        key_state = "set" if self.retell_api_key else "missing"
        telnyx_state = "set" if self.telnyx_api_key else "missing"
        glm_state = "set" if self.glm_api_key else "missing"
        return (
            f"Settings(app_env={self.app_env!r}, dry_run={self.dry_run!r}, "
            f"retell_api_key={key_state}, telnyx_api_key={telnyx_state}, "
            f"glm_api_key={glm_state}, glm_live_enabled={self.glm_live_enabled!r})"
        )


def load_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    database_url = resolve_sqlite_url(
        os.environ.get("DATABASE_URL", "sqlite:///./data/scalify.db"),
        PROJECT_ROOT,
    )
    data_dir = _data_dir(database_url)
    hosts = _csv(os.environ.get("ALLOWED_HOSTS")) or ("127.0.0.1", "localhost")
    return Settings(
        app_env=os.environ.get("APP_ENV", "development").strip() or "development",
        host=os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_port(os.environ.get("PORT", "8000")),
        database_url=database_url,
        data_dir=data_dir,
        dry_run=_bool(os.environ.get("DRY_RUN"), True),
        retell_api_key=os.environ.get("RETELL_API_KEY", "").strip(),
        retell_agent_id=os.environ.get("RETELL_AGENT_ID", "").strip(),
        retell_from_number=os.environ.get("RETELL_FROM_NUMBER", "").strip(),
        test_allowed_numbers=_normalized_allowlist(os.environ.get("TEST_ALLOWED_NUMBERS")),
        allowed_destination_countries=tuple(
            code.upper() for code in _csv(os.environ.get("ALLOWED_DESTINATION_COUNTRIES"))
        ),
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        allowed_hosts=hosts,
        max_upload_bytes=1_048_576,
        max_csv_rows=500,
        auth_required=_bool(os.environ.get("AUTH_REQUIRED"), False),
        session_secret=os.environ.get("SESSION_SECRET", "").strip(),
        default_admin_username=os.environ.get("DEFAULT_ADMIN_USERNAME", "admin").strip() or "admin",
        default_admin_password=os.environ.get("DEFAULT_ADMIN_PASSWORD", "").strip(),
        calendar_provider=os.environ.get("CALENDAR_PROVIDER", "stub").strip() or "stub",
        messaging_provider=os.environ.get("MESSAGING_PROVIDER", "stub").strip() or "stub",
        telnyx_api_key=os.environ.get("TELNYX_API_KEY", "").strip(),
        telnyx_messaging_profile_id=os.environ.get("TELNYX_MESSAGING_PROFILE_ID", "").strip(),
        telnyx_sms_from_number=_optional_e164(os.environ.get("TELNYX_SMS_FROM_NUMBER", "").strip()),
        telnyx_public_key=os.environ.get("TELNYX_PUBLIC_KEY", "").strip(),
        telnyx_sms_sender_ready=_bool(os.environ.get("TELNYX_SMS_SENDER_READY"), False),
        sms_callback_number=_optional_e164(os.environ.get("SMS_CALLBACK_NUMBER", "+13472014234").strip())
        or "+13472014234",
        meeting_duration_minutes=_port(os.environ.get("MEETING_DURATION_MINUTES", "30")) or 30,
        require_auth_for_api=_bool(os.environ.get("REQUIRE_AUTH_FOR_API"), False)
        or _bool(os.environ.get("AUTH_REQUIRED"), False),
        frontend_origin=os.environ.get("FRONTEND_ORIGIN", "http://127.0.0.1:3000").strip()
        or "http://127.0.0.1:3000",
        analysis_provider=os.environ.get("ANALYSIS_PROVIDER", "none").strip() or "none",
        analysis_api_key=os.environ.get("ANALYSIS_API_KEY", "").strip()
        or os.environ.get("OPENAI_API_KEY", "").strip(),
        analysis_api_base=os.environ.get("ANALYSIS_API_BASE", "https://api.openai.com/v1").strip()
        or "https://api.openai.com/v1",
        analysis_model=os.environ.get("ANALYSIS_MODEL", "gpt-4.1-mini").strip() or "gpt-4.1-mini",
        glm_live_enabled=_bool(os.environ.get("GLM_LIVE_ENABLED"), False),
        # Read from .env with case preserved first — Windows env vars are case-insensitive,
        # so a legacy glm_api_key entry can otherwise shadow GLM_API_KEY.
        glm_api_key=_glm_api_key_from_env(),
        glm_api_base=(
            os.environ.get("GLM_API_BASE", "https://api.z.ai/api/paas/v4/").strip()
            or "https://api.z.ai/api/paas/v4/"
        ),
        glm_live_model=(
            os.environ.get("GLM_LIVE_MODEL", "glm-5.3-flashx").strip() or "glm-5.3-flashx"
        ),
        glm_reasoning_effort=_glm_reasoning_effort(
            os.environ.get("GLM_REASONING_EFFORT", "low")
        ),
        retell_glm_test_agent_id=os.environ.get("RETELL_GLM_TEST_AGENT_ID", "").strip(),
        glm_ws_shared_secret=os.environ.get("GLM_WS_SHARED_SECRET", "").strip(),
    )


def _port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        return 8000
    if port < 1 or port > 65535:
        return 8000
    return port


def _data_dir(database_url: str) -> Path:
    if database_url.startswith("sqlite:///"):
        raw = database_url.removeprefix("sqlite:///")
        if raw != ":memory:":
            return Path(raw).parent
    path = PROJECT_ROOT / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _normalized_allowlist(value: str | None) -> tuple[str, ...]:
    numbers: list[str] = []
    for item in _csv(value):
        try:
            parsed = normalize_phone(item, None)
        except Exception:
            numbers.append(item)
            continue
        numbers.append(parsed.e164)
    return tuple(numbers)


def _is_e164(value: str) -> bool:
    try:
        parsed = normalize_phone(value, None)
    except Exception:
        return False
    return parsed.e164 == value


def _optional_e164(value: str) -> str:
    if not value:
        return ""
    try:
        return normalize_phone(value, None).e164
    except Exception:
        return value


def messaging_config_problems(settings: Settings) -> list[str]:
    """Blockers for live Telnyx SMS. Empty means config is complete enough to enable."""
    problems: list[str] = []
    provider = (settings.messaging_provider or "stub").strip().lower()
    if provider in {"", "stub"}:
        problems.append("MESSAGING_PROVIDER is stub; set telnyx for live SMS.")
        return problems
    if provider != "telnyx":
        problems.append(f"Unsupported MESSAGING_PROVIDER={provider!r}; use telnyx or stub.")
        return problems
    if not settings.telnyx_api_key:
        problems.append("TELNYX_API_KEY is missing.")
    if not settings.telnyx_messaging_profile_id:
        problems.append("TELNYX_MESSAGING_PROFILE_ID is missing.")
    if not settings.telnyx_sms_from_number:
        problems.append("TELNYX_SMS_FROM_NUMBER is missing.")
    elif not _is_e164(settings.telnyx_sms_from_number):
        problems.append("TELNYX_SMS_FROM_NUMBER must be E.164.")
    if settings.telnyx_sms_from_number and settings.sms_callback_number:
        if settings.telnyx_sms_from_number == settings.sms_callback_number:
            problems.append("SMS From number must not be the Zoom callback number.")
    if not settings.telnyx_public_key:
        problems.append("TELNYX_PUBLIC_KEY is missing (required to verify messaging webhooks).")
    if not settings.telnyx_sms_sender_ready:
        problems.append(
            "TELNYX_SMS_SENDER_READY is false. Confirm +17869848504 is SMS-capable "
            "and assigned to the messaging profile in Telnyx, then set true."
        )
    if not settings.public_base_url:
        problems.append("PUBLIC_BASE_URL is required so Telnyx can reach messaging webhooks.")
    return problems


def sms_live_ready(settings: Settings) -> bool:
    return not messaging_config_problems(settings)


def _glm_api_key_from_env() -> str:
    file_vals = dotenv_values(PROJECT_ROOT / ".env")
    for key in ("GLM_API_KEY", "glm_api_key"):
        value = str(file_vals.get(key) or "").strip()
        if value:
            return value
    return (
        os.environ.get("GLM_API_KEY", "").strip()
        or os.environ.get("glm_api_key", "").strip()
    )


def _glm_reasoning_effort(value: str | None) -> str:
    effort = (value or "low").strip().lower()
    if effort not in {"low", "high", "max"}:
        return "low"
    return effort


def glm_live_config_problems(settings: Settings) -> list[str]:
    """Blockers for the optional GLM Custom LLM test path (not production Amy)."""
    problems: list[str] = []
    if not settings.glm_live_enabled:
        problems.append("GLM_LIVE_ENABLED is false.")
        return problems
    if not settings.glm_api_key:
        problems.append("GLM_API_KEY is missing (also accepts glm_api_key).")
    if not settings.glm_live_model:
        problems.append("GLM_LIVE_MODEL is missing.")
    if not settings.retell_glm_test_agent_id:
        problems.append("RETELL_GLM_TEST_AGENT_ID is missing (separate Custom LLM test agent).")
    if not settings.public_base_url:
        problems.append("PUBLIC_BASE_URL is required so Retell can reach /llm-websocket.")
    if settings.retell_glm_test_agent_id and settings.retell_agent_id:
        if settings.retell_glm_test_agent_id == settings.retell_agent_id:
            problems.append(
                "RETELL_GLM_TEST_AGENT_ID must differ from RETELL_AGENT_ID "
                "(do not point production Amy at Custom LLM)."
            )
    return problems


def glm_llm_websocket_url(settings: Settings) -> str:
    """Public Custom LLM URL for Retell (call_id is appended by Retell)."""
    base = (settings.public_base_url or "").rstrip("/")
    if not base:
        return ""
    if base.startswith("https://"):
        ws = "wss://" + base[len("https://") :]
    elif base.startswith("http://"):
        ws = "ws://" + base[len("http://") :]
    else:
        ws = base
    url = f"{ws.rstrip('/')}/llm-websocket"
    if settings.glm_ws_shared_secret:
        from urllib.parse import urlencode

        url = f"{url}?{urlencode({'token': settings.glm_ws_shared_secret})}"
    return url


def glm_live_selectable(settings: Settings) -> bool:
    """True when operator may opt a manual allowlisted call into the GLM test agent."""
    return (
        settings.glm_live_enabled
        and bool(settings.glm_api_key)
        and bool(settings.retell_glm_test_agent_id)
        and settings.retell_glm_test_agent_id != settings.retell_agent_id
    )


def live_config_problems(settings: Settings) -> list[str]:
    """Problems that block every live call. Empty means the process is configured."""
    problems: list[str] = []
    if settings.dry_run:
        problems.append("DRY_RUN is true, so live calls stay off.")
    if not settings.retell_api_key:
        problems.append("RETELL_API_KEY is missing.")
    if not settings.retell_agent_id:
        problems.append("RETELL_AGENT_ID is missing.")
    if not settings.retell_from_number:
        problems.append("RETELL_FROM_NUMBER is missing.")
    else:
        try:
            normalize_phone(settings.retell_from_number, None)
        except Exception:
            problems.append("RETELL_FROM_NUMBER must be an E.164 number.")
    if not settings.test_allowed_numbers:
        problems.append("TEST_ALLOWED_NUMBERS is empty. Live tests fail closed.")
    elif any(not _is_e164(number) for number in settings.test_allowed_numbers):
        problems.append("TEST_ALLOWED_NUMBERS must contain comma-separated E.164 numbers.")
    if not settings.allowed_destination_countries:
        problems.append(
            "ALLOWED_DESTINATION_COUNTRIES is empty. Live tests fail closed."
        )
    return problems


def configuration_checklist(settings: Settings) -> list[dict[str, str | bool]]:
    problems = set(live_config_problems(settings))
    rows = [
        ("Simulation default", settings.dry_run, "DRY_RUN is true." if settings.dry_run else "DRY_RUN is false."),
        ("Retell API key", bool(settings.retell_api_key) and "RETELL_API_KEY is missing." not in problems, "Saved in the environment." if settings.retell_api_key else "Not set."),
        ("Retell agent", bool(settings.retell_agent_id), settings.retell_agent_id or "Not set."),
        ("Originating number", "RETELL_FROM_NUMBER is missing." not in problems and "RETELL_FROM_NUMBER must be an E.164 number." not in problems and bool(settings.retell_from_number), settings.retell_from_number or "Not set."),
        ("Live-test numbers", bool(settings.test_allowed_numbers), ", ".join(settings.test_allowed_numbers) or "Not set."),
        ("Destination countries", bool(settings.allowed_destination_countries), ", ".join(settings.allowed_destination_countries) or "Not set."),
    ]
    return [{"label": label, "ok": ok, "detail": detail} for label, ok, detail in rows]
