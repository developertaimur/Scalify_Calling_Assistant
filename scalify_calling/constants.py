"""Shared labels and state names for the first milestone."""

SERVICES: tuple[tuple[str, str], ...] = (
    ("google_ads", "Google Ads management"),
    ("meta_ads", "Meta Ads management"),
    ("website_development", "Website development"),
    ("graphic_design", "Graphic design"),
    ("other", "Other"),
)
SERVICE_LABELS = dict(SERVICES)

SERVICE_ALIASES = {
    "google ads": "google_ads",
    "google ads management": "google_ads",
    "google_ads": "google_ads",
    "meta ads": "meta_ads",
    "meta ads management": "meta_ads",
    "facebook ads": "meta_ads",
    "meta_ads": "meta_ads",
    "website": "website_development",
    "website development": "website_development",
    "web development": "website_development",
    "website_development": "website_development",
    "graphic design": "graphic_design",
    "graphic_design": "graphic_design",
    "other": "other",
}

PERMISSIONS = ("unknown", "granted", "denied")

LEAD_STATUSES = (
    "new",
    "reviewed",
    "contacted",
    "interested",
    "callback_requested",
    "not_interested",
    "do_not_contact",
    "invalid",
)

SIMULATION_SCENARIOS = (
    "interested",
    "busy",
    "not_interested",
    "no_answer",
    "failed",
    "callback_requested",
)

# Spoken prompt variables. Notes are intentionally absent.
DYNAMIC_VARIABLE_NAMES = ("customer_name", "company_name", "service_needed")

# Post-call extraction keys to configure on the existing Retell agent.
ANALYSIS_INTEREST_KEY = "customer_interest"
ANALYSIS_CALLBACK_PREF_KEY = "callback_preference"
ANALYSIS_CALLBACK_TZ_KEY = "callback_timezone"

ACTIVE_LIVE_STATUSES = frozenset(
    {"dispatching", "uncertain", "needs_review", "registered", "ongoing"}
)
TERMINAL_CALL_STATUSES = frozenset({"ended", "error", "not_connected"})

PROVIDER_STATUS_RANK = {
    "registered": 1,
    "ongoing": 2,
    "not_connected": 3,
    "ended": 3,
    "error": 3,
}

INTEREST_FROM_ANALYSIS = {
    "interested": "interested",
    "not_interested": "not_interested",
    "not interested": "not_interested",
    "callback_requested": "callback_requested",
    "callback requested": "callback_requested",
    "unknown": "unknown",
}

CSV_FIELDS = (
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

MAX_UPLOAD_BYTES = 1_048_576
MAX_CSV_ROWS = 500
IDEMPOTENCY_REPLAY_MINUTES = 50
