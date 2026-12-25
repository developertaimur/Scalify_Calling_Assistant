import threading

import httpx
import retell

from scalify_calling.call_service import initiate_live_call, reconcile_attempt
from scalify_calling.models import CallAttempt, LiveCallLock
from tests.conftest import add_lead


def test_same_token_and_active_call_do_not_create_two_calls(live_app, gateway):
    lead_id = add_lead(live_app)
    first = initiate_live_call(
        session_factory=live_app.state.session_factory,
        settings=live_app.state.settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token="a" * 32,
        confirm_paid=True,
    )
    second = initiate_live_call(
        session_factory=live_app.state.session_factory,
        settings=live_app.state.settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token="a" * 32,
        confirm_paid=True,
    )
    third = initiate_live_call(
        session_factory=live_app.state.session_factory,
        settings=live_app.state.settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token="b" * 32,
        confirm_paid=True,
    )
    assert first.ok and second.duplicate and second.attempt_id == first.attempt_id
    assert third.ok is False
    assert third.error_code == "active_call"
    assert len(gateway.created) == 1


def test_concurrent_claims_create_one_call(live_app, gateway):
    lead_id = add_lead(live_app)
    gateway.wait = True
    gateway.entered = threading.Event()
    gateway.release = threading.Event()
    results = []

    def run(token: str) -> None:
        results.append(
            initiate_live_call(
                session_factory=live_app.state.session_factory,
                settings=live_app.state.settings,
                gateway=gateway,
                lead_id=lead_id,
                client_token=token,
                confirm_paid=True,
            )
        )

    worker = threading.Thread(target=run, args=("c" * 32,))
    worker.start()
    assert gateway.entered.wait(5)
    run("d" * 32)
    gateway.release.set()
    worker.join(5)
    assert len(gateway.created) == 1
    assert sum(1 for result in results if result.ok and not result.duplicate) == 1
    assert any(result.error_code == "active_call" for result in results)
    with live_app.state.session_factory() as session:
        assert session.query(CallAttempt).count() == 1


def test_uncertain_attempt_is_not_retried_until_reconciliation(live_app, gateway):
    lead_id = add_lead(live_app)
    request = httpx.Request("POST", "https://api.retellai.com/v2/create-phone-call")
    gateway.create_error = retell.APIConnectionError(
        message="timed out test-key-not-real",
        request=request,
    )
    first = initiate_live_call(
        session_factory=live_app.state.session_factory,
        settings=live_app.state.settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token="e" * 32,
        confirm_paid=True,
    )
    blocked = initiate_live_call(
        session_factory=live_app.state.session_factory,
        settings=live_app.state.settings,
        gateway=gateway,
        lead_id=lead_id,
        client_token="f" * 32,
        confirm_paid=True,
    )
    assert first.error_code == "network_failure"
    assert blocked.error_code == "active_call"
    assert len(gateway.created) == 1
    with live_app.state.session_factory() as session:
        attempt = session.get(CallAttempt, first.attempt_id)
        assert attempt.technical_status == "uncertain"
        assert "test-key-not-real" not in (attempt.error_detail or "")
        lock = session.get(LiveCallLock, 1)
        assert lock.call_attempt_id == attempt.id
        original_key = attempt.public_id
    gateway.create_error = None
    reconciled = reconcile_attempt(
        session_factory=live_app.state.session_factory,
        settings=live_app.state.settings,
        gateway=gateway,
        attempt_id=first.attempt_id,
    )
    assert reconciled.ok
    assert gateway.created[1]["idempotency_key"] == original_key
    with live_app.state.session_factory() as session:
        attempt = session.get(CallAttempt, first.attempt_id)
        assert attempt.retell_call_id == "call_test_1"
        assert attempt.technical_status == "registered"
