"""Manual simulation and one live test call at a time."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from scalify_calling.config import Settings, glm_live_selectable, live_config_problems
from scalify_calling.constants import (
    ACTIVE_LIVE_STATUSES,
    ANALYSIS_CALLBACK_PREF_KEY,
    ANALYSIS_CALLBACK_TZ_KEY,
    ANALYSIS_INTEREST_KEY,
    DYNAMIC_VARIABLE_NAMES,
    IDEMPOTENCY_REPLAY_MINUTES,
    INTEREST_FROM_ANALYSIS,
    PROVIDER_STATUS_RANK,
    SERVICE_LABELS,
    SIMULATION_SCENARIOS,
    TERMINAL_CALL_STATUSES,
)
from scalify_calling.models import CallAttempt, Lead, LiveCallLock
from scalify_calling.retell_gateway import (
    ProviderFailure,
    as_mapping,
    build_dynamic_variables,
    describe_provider_error,
    object_value,
)
from scalify_calling.routing import RouteError, select_route
from scalify_calling.timeutil import as_utc, milliseconds_to_utc, utcnow, validate_timezone

_TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


@dataclass
class CallActionResult:
    ok: bool
    error_code: str | None = None
    error_message: str | None = None
    attempt_id: int | None = None
    duplicate: bool = False


def new_client_token() -> str:
    return uuid.uuid4().hex


def live_call_blockers(settings: Settings, lead: Lead, session: Session) -> list[str]:
    from scalify_calling.domain.eligibility import lead_call_blockers as eligibility_blockers

    blockers = list(live_config_problems(settings))
    blockers.extend(eligibility_blockers(session, settings, lead))
    if lead.phone_e164 not in settings.test_allowed_numbers:
        blockers.append("This number is not in TEST_ALLOWED_NUMBERS.")
    if settings.retell_from_number and lead.phone_e164 == settings.retell_from_number:
        blockers.append(
            "Cannot dial the Retell from-number as the destination. Use a different test phone (lead #1)."
        )
    lock = session.get(LiveCallLock, 1)
    if lock and lock.call_attempt_id:
        active = session.get(CallAttempt, lock.call_attempt_id)
        if active and active.technical_status in ACTIVE_LIVE_STATUSES:
            blockers.append("Another live test call is still active or waiting for reconciliation.")
    return blockers


def simulate_call(
    session: Session,
    lead: Lead,
    scenario: str,
    client_token: str,
) -> CallActionResult:
    if not _TOKEN.match(client_token or ""):
        return CallActionResult(False, "token", "The form token was missing. Reload the page.")
    existing = session.scalar(select(CallAttempt).where(CallAttempt.client_token == client_token))
    if existing is not None:
        return CallActionResult(True, attempt_id=existing.id, duplicate=True)
    if scenario not in SIMULATION_SCENARIOS:
        return CallActionResult(False, "scenario", "Choose a simulation scenario.")
    now = utcnow()
    attempt = _simulated_attempt(lead, scenario, client_token, now)
    session.add(attempt)
    session.commit()
    return CallActionResult(True, attempt_id=attempt.id)


def initiate_live_call(
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    gateway: Any,
    lead_id: int,
    client_token: str,
    confirm_paid: bool,
    use_glm_test: bool = False,
) -> CallActionResult:
    if not _TOKEN.match(client_token or ""):
        return CallActionResult(False, "token", "The form token was missing. Reload the page.")
    if not confirm_paid:
        return CallActionResult(
            False,
            "confirm",
            "Confirm that this live test uses paid Retell services before placing it.",
        )
    agent_id = settings.retell_agent_id
    if use_glm_test:
        if not glm_live_selectable(settings):
            return CallActionResult(
                False,
                "glm_test",
                "GLM live test is not selectable. Enable GLM_LIVE_ENABLED, set GLM_API_KEY, "
                "and configure a separate RETELL_GLM_TEST_AGENT_ID (not RETELL_AGENT_ID).",
            )
        agent_id = settings.retell_glm_test_agent_id
    try:
        claimed = _claim_live_attempt(
            session_factory,
            settings,
            lead_id,
            client_token,
            agent_id=agent_id,
        )
    except Exception as exc:
        return CallActionResult(
            False,
            "provider_error",
            f"Could not reserve a live call attempt: {exc.__class__.__name__}.",
        )
    if not claimed.ok or claimed.duplicate or claimed.attempt_id is None:
        return claimed
    try:
        with session_factory() as session:
            attempt = session.get(CallAttempt, claimed.attempt_id)
            if attempt is None:
                return CallActionResult(False, "missing", "The call attempt could not be found.")
            payload = _stored_request(attempt)
        response = gateway.create_phone_call(**payload)
    except Exception as exc:
        failure = describe_provider_error(exc, settings.retell_api_key)
        _record_failure(session_factory, claimed.attempt_id, failure)
        return CallActionResult(
            False,
            failure.category,
            failure.detail,
            attempt_id=claimed.attempt_id,
        )
    call = as_mapping(response)
    call_id = object_value(response, "call_id") or call.get("call_id")
    if not call_id:
        _record_failure(
            session_factory,
            claimed.attempt_id,
            ProviderFailure(
                "uncertain",
                "network_failure",
                "Retell did not return a call id. The attempt was stored and was not retried automatically.",
            ),
        )
        return CallActionResult(
            False,
            "network_failure",
            "Retell did not return a call id. The attempt was stored and was not retried automatically.",
            attempt_id=claimed.attempt_id,
        )
    _record_success(session_factory, claimed.attempt_id, str(call_id), call)
    return CallActionResult(True, attempt_id=claimed.attempt_id)


def reconcile_attempt(
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    gateway: Any,
    attempt_id: int,
) -> CallActionResult:
    with session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        if attempt is None or attempt.mode != "live":
            return CallActionResult(False, "missing", "That live attempt does not exist.")
        if attempt.technical_status not in {"dispatching", "uncertain", "needs_review"}:
            return CallActionResult(False, "state", "This attempt is not waiting for reconciliation.")
        if attempt.retell_call_id:
            return CallActionResult(False, "state", "This attempt already has a Retell call id. Refresh it instead.")
        started = as_utc(attempt.dispatched_at or attempt.created_at)
        if started is None or utcnow() - started > timedelta(minutes=IDEMPOTENCY_REPLAY_MINUTES):
            attempt.technical_status = "needs_review"
            attempt.error_category = "needs_review"
            attempt.error_detail = (
                "The idempotency window has passed. Retell keeps a successful create response for about one hour. "
                "Check the Retell dashboard before releasing this attempt."
            )
            attempt.updated_at = utcnow()
            session.commit()
            return CallActionResult(False, "needs_review", attempt.error_detail, attempt_id=attempt.id)
        payload = _stored_request(attempt)
    try:
        response = gateway.create_phone_call(**payload)
    except Exception as exc:
        failure = describe_provider_error(exc, settings.retell_api_key)
        _record_failure(session_factory, attempt_id, failure)
        return CallActionResult(False, failure.category, failure.detail, attempt_id=attempt_id)
    call_id = object_value(response, "call_id")
    if not call_id:
        _record_failure(
            session_factory,
            attempt_id,
            ProviderFailure(
                "uncertain",
                "network_failure",
                "Reconciliation did not return a call id. The attempt was not retried automatically.",
            ),
        )
        return CallActionResult(
            False,
            "network_failure",
            "Reconciliation did not return a call id. The attempt was not retried automatically.",
            attempt_id=attempt_id,
        )
    _record_success(session_factory, attempt_id, str(call_id), as_mapping(response))
    return CallActionResult(True, attempt_id=attempt_id)


def end_live_attempt(
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    gateway: Any,
    attempt_id: int,
) -> CallActionResult:
    """Operator end-call: stop an in-progress Retell call, or release an uncertain lock."""
    with session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        if attempt is None or attempt.mode != "live":
            return CallActionResult(False, "missing", "That live attempt does not exist.")
        call_id = (attempt.retell_call_id or "").strip()
        tech = (attempt.technical_status or "").lower()

        # Uncertain / stuck without a confirmed Retell id: release so another call can start.
        if not call_id and tech in {"uncertain", "needs_review", "dispatching"}:
            return release_reviewed_attempt(session, attempt, confirmed=True)

        if not call_id:
            return CallActionResult(
                False,
                "state",
                "No Retell call id on this attempt — nothing to hang up.",
                attempt_id=attempt.id,
            )

        if tech in TERMINAL_CALL_STATUSES | {"closed_unconfirmed", "failed", "not_connected", "simulated"}:
            return CallActionResult(
                False,
                "state",
                "This call is already finished.",
                attempt_id=attempt.id,
            )

    try:
        gateway.stop_call(call_id)
    except Exception as exc:
        failure = describe_provider_error(exc, settings.retell_api_key)
        return CallActionResult(
            False,
            failure.category,
            f"Could not stop the call: {failure.detail}",
            attempt_id=attempt_id,
        )

    # Pull final status from Retell after stop.
    refreshed = refresh_attempt(
        session_factory=session_factory,
        settings=settings,
        gateway=gateway,
        attempt_id=attempt_id,
    )
    if refreshed.ok:
        return CallActionResult(True, attempt_id=attempt_id)
    return CallActionResult(
        True,
        attempt_id=attempt_id,
        error_code=None,
        error_message="Stop requested. Refresh if status has not updated yet.",
    )


def end_live_attempt_for_lead(
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    gateway: Any,
    lead_id: int,
) -> CallActionResult:
    """End the lead's current active/uncertain live attempt, if any."""
    with session_factory() as session:
        attempt = session.scalar(
            select(CallAttempt)
            .where(
                CallAttempt.lead_id == lead_id,
                CallAttempt.mode == "live",
                CallAttempt.technical_status.in_(
                    tuple(ACTIVE_LIVE_STATUSES | {"uncertain", "needs_review"})
                ),
            )
            .order_by(CallAttempt.id.desc())
            .limit(1)
        )
        if attempt is None:
            return CallActionResult(False, "state", "No active or uncertain live call for this lead.")
        attempt_id = attempt.id
    return end_live_attempt(
        session_factory=session_factory,
        settings=settings,
        gateway=gateway,
        attempt_id=attempt_id,
    )


def release_reviewed_attempt(session: Session, attempt: CallAttempt, confirmed: bool) -> CallActionResult:
    if attempt.mode != "live" or attempt.technical_status not in {"uncertain", "needs_review", "dispatching"}:
        return CallActionResult(False, "state", "This attempt cannot be released.")
    if attempt.retell_call_id:
        return CallActionResult(False, "state", "This attempt has a Retell call id. Refresh it instead of releasing it.")
    if not confirmed:
        return CallActionResult(
            False,
            "confirm",
            "Confirm that you checked Retell and this attempt did not create a call.",
        )
    attempt.technical_status = "closed_unconfirmed"
    attempt.business_outcome = "unavailable"
    attempt.interest_outcome = "unavailable"
    attempt.analysis_state = "unavailable"
    attempt.error_category = "closed_after_review"
    attempt.error_detail = "Closed after a manual check that Retell did not create this call."
    attempt.updated_at = utcnow()
    _release_lock(session, attempt.id)
    session.commit()
    return CallActionResult(True, attempt_id=attempt.id)


def refresh_attempt(
    *,
    session_factory: sessionmaker[Session],
    settings: Settings,
    gateway: Any,
    attempt_id: int,
) -> CallActionResult:
    with session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        if attempt is None:
            return CallActionResult(False, "missing", "That call does not exist.")
        if attempt.mode != "live" or not attempt.retell_call_id:
            return CallActionResult(False, "state", "Only a live call with a Retell call id can be refreshed.")
        call_id = attempt.retell_call_id
    try:
        response = gateway.retrieve_call(call_id)
    except Exception as exc:
        failure = describe_provider_error(exc, settings.retell_api_key)
        return CallActionResult(False, failure.category, failure.detail, attempt_id=attempt_id)
    with session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        if attempt is None:
            return CallActionResult(False, "missing", "That call does not exist.")
        merge_provider_snapshot(session, attempt, as_mapping(response), event="refresh")
        session.commit()
    return CallActionResult(True, attempt_id=attempt_id)


def merge_provider_snapshot(session: Session, attempt: CallAttempt, call: dict[str, Any], *, event: str) -> None:
    incoming = _clean_status(call.get("call_status"))
    if incoming and _can_advance(attempt, incoming):
        attempt.provider_status = incoming
        attempt.technical_status = incoming
    call_id = call.get("call_id")
    if call_id and not attempt.retell_call_id:
        attempt.retell_call_id = str(call_id)
    _fill_text(attempt, "disconnection_reason", call.get("disconnection_reason"), 80)
    _fill_text(attempt, "transcript", call.get("transcript"), 200_000)
    recording = call.get("recording_url")
    if isinstance(recording, str) and recording.strip() and not attempt.recording_url:
        attempt.recording_url = recording.strip()[:500]
    transcript_object = call.get("transcript_object")
    if transcript_object is not None:
        try:
            attempt.transcript_object_json = json.dumps(transcript_object)[:500_000]
        except (TypeError, ValueError):
            pass
    agent_version = call.get("agent_version")
    if agent_version is not None and not (attempt.retell_agent_version or "").strip():
        attempt.retell_agent_version = str(agent_version)[:64]
    duration = call.get("duration_ms")
    if isinstance(duration, int | float):
        attempt.duration_ms = int(duration)
    started = milliseconds_to_utc(call.get("start_timestamp"))
    ended = milliseconds_to_utc(call.get("end_timestamp"))
    if started is not None:
        attempt.started_at = started
    if ended is not None:
        attempt.ended_at = ended
    analysis = call.get("call_analysis")
    if event == "call_analyzed" or isinstance(analysis, dict):
        _apply_analysis(
            attempt,
            analysis if isinstance(analysis, dict) else None,
            event == "call_analyzed",
            session=session,
        )
    attempt.updated_at = utcnow()
    try:
        from scalify_calling.services.provisional_summary_service import maybe_update_provisional_summary

        maybe_update_provisional_summary(session, attempt)
    except Exception:
        pass
    if attempt.technical_status in TERMINAL_CALL_STATUSES or attempt.provider_status in TERMINAL_CALL_STATUSES:
        _release_lock(session, attempt.id)


def _claim_live_attempt(
    session_factory: sessionmaker[Session],
    settings: Settings,
    lead_id: int,
    client_token: str,
    *,
    agent_id: str | None = None,
) -> CallActionResult:
    with session_factory() as session:
        existing = session.scalar(select(CallAttempt).where(CallAttempt.client_token == client_token))
        if existing is not None:
            return CallActionResult(True, attempt_id=existing.id, duplicate=True)
        lead = session.get(Lead, lead_id)
        if lead is None:
            return CallActionResult(False, "missing", "That lead does not exist.")
        blockers = live_call_blockers(settings, lead, session)
        if blockers:
            code = "active_call" if any("still active" in item for item in blockers) else "blocked"
            return CallActionResult(False, code, blockers[0])
        try:
            route = select_route(settings, lead.phone_region)
        except RouteError as exc:
            return CallActionResult(False, "route", exc.message)
        variables = build_dynamic_variables(lead)
        variables["service_needed"] = SERVICE_LABELS.get(lead.service_needed, variables["service_needed"])
        from scalify_calling.services.voicemail_service import (
            get_or_create_policy as get_voicemail_policy,
            render_voicemail_text,
            voicemail_ready,
        )

        vm_policy = get_voicemail_policy(session)
        vm_text = render_voicemail_text(vm_policy, lead) if voicemail_ready(vm_policy) else ""
        from scalify_calling.services.knowledge_pitch_service import current_published_stamp

        stamp = current_published_stamp(session)
        now = utcnow()
        attempt = CallAttempt(
            public_id="ca" + uuid.uuid4().hex,
            client_token=client_token,
            lead_id=lead.id,
            mode="live",
            technical_status="dispatching",
            business_outcome="pending",
            interest_outcome="pending",
            analysis_state="pending",
            from_number=route.from_number,
            to_number=lead.phone_e164,
            retell_agent_id=(agent_id or settings.retell_agent_id),
            service_requested=lead.service_needed,
            variables_json=json.dumps(variables, separators=(",", ":")),
            prompt_version_label=str(stamp.get("prompt_version_label") or "unknown"),
            knowledge_pitch_version_id=stamp.get("knowledge_pitch_version_id"),  # type: ignore[arg-type]
            retell_agent_version=str(stamp.get("retell_agent_version") or ""),
            voicemail_text=vm_text,
            voicemail_detected=False,
            voicemail_left=False,
            dispatched_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(attempt)
        session.flush()
        claimed = session.execute(
            update(LiveCallLock)
            .where(LiveCallLock.id == 1, LiveCallLock.call_attempt_id.is_(None))
            .values(call_attempt_id=attempt.id)
        )
        if claimed.rowcount != 1:
            holder = session.get(LiveCallLock, 1)
            holder_id = holder.call_attempt_id if holder else None
            active = session.get(CallAttempt, holder_id) if holder_id else None
            stale = active is None or active.technical_status not in ACTIVE_LIVE_STATUSES
            if stale and holder_id is not None:
                replaced = session.execute(
                    update(LiveCallLock)
                    .where(LiveCallLock.id == 1, LiveCallLock.call_attempt_id == holder_id)
                    .values(call_attempt_id=attempt.id)
                )
                if replaced.rowcount != 1:
                    session.rollback()
                    return CallActionResult(False, "active_call", "Another live test call is already in progress.")
            else:
                session.rollback()
                return CallActionResult(False, "active_call", "Another live test call is already in progress.")
        session.commit()
        return CallActionResult(True, attempt_id=attempt.id)


def _stored_request(attempt: CallAttempt) -> dict[str, Any]:
    variables = json.loads(attempt.variables_json or "{}")
    if set(variables) - set(DYNAMIC_VARIABLE_NAMES):
        raise RuntimeError("Stored call variables are not an allowed set.")
    payload: dict[str, Any] = {
        "from_number": attempt.from_number,
        "to_number": attempt.to_number,
        "idempotency_key": attempt.public_id,
        "lead_id": attempt.lead_id,
        "call_attempt_id": attempt.public_id,
        "variables": variables,
        "agent_id": attempt.retell_agent_id,
    }
    # Per-call voicemail: leave rendered static text only when prepared at claim time.
    # Otherwise hang up on answering machine — never invent a callback number.
    if (attempt.voicemail_text or "").strip():
        payload["agent_override"] = {
            "agent": {
                "voicemail_option": {
                    "action": {"type": "static_text", "text": attempt.voicemail_text.strip()},
                }
            }
        }
    else:
        payload["agent_override"] = {
            "agent": {"voicemail_option": {"action": {"type": "hangup"}}}
        }
    return payload


def _record_success(
    session_factory: sessionmaker[Session],
    attempt_id: int,
    call_id: str,
    call: dict[str, Any],
) -> None:
    with session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        if attempt is None:
            return
        snapshot = dict(call)
        snapshot["call_id"] = call_id
        snapshot.setdefault("call_status", "registered")
        merge_provider_snapshot(session, attempt, snapshot, event="create")
        session.commit()


def _record_failure(
    session_factory: sessionmaker[Session],
    attempt_id: int,
    failure: ProviderFailure,
) -> None:
    with session_factory() as session:
        attempt = session.get(CallAttempt, attempt_id)
        if attempt is None:
            return
        if attempt.technical_status in TERMINAL_CALL_STATUSES and attempt.retell_call_id:
            session.commit()
            return
        attempt.error_category = failure.category
        attempt.error_detail = failure.detail
        attempt.updated_at = utcnow()
        if failure.disposition == "uncertain":
            attempt.technical_status = "uncertain"
            attempt.business_outcome = "pending"
        else:
            attempt.technical_status = "failed"
            attempt.business_outcome = "failed"
            attempt.interest_outcome = "unavailable"
            attempt.analysis_state = "unavailable"
            _release_lock(session, attempt.id)
        session.commit()


def _release_lock(session: Session, attempt_id: int) -> None:
    session.execute(
        update(LiveCallLock)
        .where(LiveCallLock.call_attempt_id == attempt_id)
        .values(call_attempt_id=None)
    )


def _can_advance(attempt: CallAttempt, incoming: str) -> bool:
    if attempt.technical_status == "closed_unconfirmed":
        return False
    current = attempt.provider_status
    incoming_rank = PROVIDER_STATUS_RANK.get(incoming, 0)
    if incoming_rank == 0:
        return False
    if current in TERMINAL_CALL_STATUSES or attempt.technical_status in TERMINAL_CALL_STATUSES:
        return False
    current_rank = PROVIDER_STATUS_RANK.get(current or "", 0)
    return incoming_rank > current_rank


def _clean_status(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text in PROVIDER_STATUS_RANK:
        return text
    return None


def _fill_text(attempt: CallAttempt, field: str, value: Any, limit: int) -> None:
    if not isinstance(value, str):
        return
    text = value.strip()
    if not text:
        return
    if len(text) > limit:
        text = text[: limit - 14] + " [truncated]"
    setattr(attempt, field, text)


def _tool_confirmed_callback(session: Session, attempt: CallAttempt) -> bool:
    """True when request_callback already saved confirmed details for this attempt."""
    from scalify_calling.services.appointment_service import callback_for_attempt

    row = callback_for_attempt(session, attempt.id)
    return row is not None and bool(row.preferred_window or row.preferred_at)


def _apply_analysis(
    attempt: CallAttempt,
    analysis: dict[str, Any] | None,
    analyzed_event: bool,
    *,
    session: Session | None = None,
) -> None:
    confirmed_callback = False
    if session is not None:
        confirmed_callback = _tool_confirmed_callback(session, attempt)

    if analysis is None:
        if analyzed_event and attempt.interest_outcome == "pending":
            attempt.analysis_state = "unavailable"
            attempt.interest_outcome = "unknown"
            if attempt.business_outcome == "pending":
                attempt.business_outcome = "unknown"
        return
    attempt.analysis_state = "received"
    summary = analysis.get("call_summary")
    if isinstance(summary, str) and summary.strip():
        # Always allow final summary; never wipe tool-saved callback fields below.
        attempt.summary = summary.strip()[:8000]
        if confirmed_callback and session is not None:
            from scalify_calling.services.appointment_service import callback_for_attempt

            cb = callback_for_attempt(session, attempt.id)
            if cb is not None and not (cb.conversation_summary or "").strip():
                cb.conversation_summary = attempt.summary[:8000]
                cb.updated_at = utcnow()
    custom = analysis.get("custom_analysis_data")
    mapped = "unknown"
    if not isinstance(custom, dict) or ANALYSIS_INTEREST_KEY not in custom:
        if attempt.interest_outcome == "pending":
            attempt.interest_outcome = "unknown"
        if attempt.business_outcome == "pending":
            attempt.business_outcome = "unknown"
    else:
        mapped = INTEREST_FROM_ANALYSIS.get(
            str(custom.get(ANALYSIS_INTEREST_KEY) or "").strip().lower(), "unknown"
        )
        if confirmed_callback:
            # Preserve tool-confirmed callback outcome and schedule details.
            if attempt.interest_outcome != "callback_requested":
                attempt.interest_outcome = "callback_requested"
            if attempt.business_outcome != "callback_requested":
                attempt.business_outcome = "callback_requested"
        else:
            attempt.interest_outcome = mapped
            if mapped in {"interested", "not_interested", "callback_requested"}:
                attempt.business_outcome = mapped
            elif attempt.business_outcome == "pending":
                attempt.business_outcome = "unknown"
            preference = custom.get(ANALYSIS_CALLBACK_PREF_KEY)
            if isinstance(preference, str) and preference.strip():
                attempt.callback_preference = preference.strip()[:500]
            timezone_name = custom.get(ANALYSIS_CALLBACK_TZ_KEY)
            if isinstance(timezone_name, str) and timezone_name.strip():
                try:
                    attempt.callback_timezone = validate_timezone(timezone_name)
                except ValueError:
                    attempt.callback_timezone = None
        lead = attempt.lead
        outcome_for_lead = "callback_requested" if confirmed_callback else mapped
        if (
            attempt.mode == "live"
            and outcome_for_lead in {"interested", "not_interested", "callback_requested"}
            and lead is not None
            and not lead.do_not_contact
            and not lead.example_record
        ):
            lead.status = outcome_for_lead
            lead.updated_at = utcnow()

    # Safety net: agent may verbally promise a follow-up without calling request_callback.
    if session is not None and attempt.mode == "live" and not confirmed_callback:
        from scalify_calling.services.appointment_service import ensure_board_callback_for_attempt

        ensure_board_callback_for_attempt(session, attempt, source="call_analysis")


def _simulated_attempt(lead: Lead, scenario: str, client_token: str, now) -> CallAttempt:  # type: ignore[no-untyped-def]
    transcripts = {
        "interested": (
            "[SIMULATED] This is not a real call and was not produced by Retell.\n"
            "Agent: Hi, this is a simulated call from Scalify Agency.\n"
            "Customer: Yes, I would like to talk about the service.\n"
        ),
        "busy": (
            "[SIMULATED] This is not a real call and was not produced by Retell.\n"
            "Result: The simulated line was busy.\n"
        ),
        "not_interested": (
            "[SIMULATED] This is not a real call and was not produced by Retell.\n"
            "Agent: Hi, this is a simulated call from Scalify Agency.\n"
            "Customer: No thanks, I am not interested.\n"
        ),
        "no_answer": (
            "[SIMULATED] This is not a real call and was not produced by Retell.\n"
            "Result: The simulated call was not answered.\n"
        ),
        "failed": (
            "[SIMULATED] This is not a real call and was not produced by Retell.\n"
            "Result: The simulated attempt failed before a conversation.\n"
        ),
        "callback_requested": (
            "[SIMULATED] This is not a real call and was not produced by Retell.\n"
            "Customer: Please call me back later. This is not a booked appointment.\n"
        ),
    }
    summaries = {
        "interested": "[SIMULATED] The fictional customer was interested. This summary was created locally.",
        "busy": "[SIMULATED] The fictional line was busy. No interest was established.",
        "not_interested": "[SIMULATED] The fictional customer was not interested.",
        "no_answer": "[SIMULATED] The fictional call was not answered.",
        "failed": "[SIMULATED] The fictional attempt failed. No provider was contacted.",
        "callback_requested": "[SIMULATED] The fictional customer asked for a callback. This is not an appointment.",
    }
    technical = "failed" if scenario == "failed" else "simulated"
    business = {
        "interested": "interested",
        "busy": "busy",
        "not_interested": "not_interested",
        "no_answer": "no_answer",
        "failed": "failed",
        "callback_requested": "callback_requested",
    }[scenario]
    interest = {
        "interested": "interested",
        "busy": "unknown",
        "not_interested": "not_interested",
        "no_answer": "unknown",
        "failed": "unavailable",
        "callback_requested": "callback_requested",
    }[scenario]
    reason = {
        "interested": "agent_hangup",
        "busy": "dial_busy",
        "not_interested": "user_hangup",
        "no_answer": "dial_no_answer",
        "failed": "error_unknown",
        "callback_requested": "user_hangup",
    }[scenario]
    duration = {"interested": 42000, "not_interested": 25000, "callback_requested": 30000}.get(scenario)
    callback_preference = None
    callback_timezone = None
    if scenario == "callback_requested":
        callback_preference = "[SIMULATED] Weekday morning. Not a booked appointment."
        callback_timezone = lead.timezone_name
    return CallAttempt(
        public_id="sim" + uuid.uuid4().hex,
        client_token=client_token,
        lead_id=lead.id,
        mode="simulation",
        technical_status=technical,
        provider_status=None,
        business_outcome=business,
        from_number="",
        to_number=lead.phone_e164,
        service_requested=lead.service_needed,
        variables_json="",
        started_at=now,
        ended_at=now,
        duration_ms=duration,
        disconnection_reason=reason,
        transcript=transcripts[scenario],
        summary=summaries[scenario],
        interest_outcome=interest,
        callback_preference=callback_preference,
        callback_timezone=callback_timezone,
        error_category="simulated_failure" if scenario == "failed" else None,
        error_detail="Simulated failure. No provider was contacted." if scenario == "failed" else None,
        scenario=scenario,
        analysis_state="simulated",
        created_at=now,
        updated_at=now,
    )
