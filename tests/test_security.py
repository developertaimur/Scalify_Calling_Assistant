from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError

from scalify_calling.db import sqlite_status
from scalify_calling.models import CallAttempt
from scalify_calling.timeutil import as_utc
from tests.conftest import add_lead


def test_sqlite_pragmas_and_foreign_keys(app):
    status = sqlite_status(app.state.engine)
    assert status["foreign_keys"] == 1
    assert status["journal_mode"] == "wal"
    assert int(status["busy_timeout"]) >= 5000
    with app.state.session_factory() as session:
        session.add(
            CallAttempt(
                public_id="ca" + "9" * 32,
                client_token="9" * 32,
                lead_id=999999,
                mode="simulation",
                technical_status="simulated",
                to_number="+12015550123",
                business_outcome="pending",
                interest_outcome="pending",
            )
        )
        try:
            session.commit()
            raised = False
        except IntegrityError:
            session.rollback()
            raised = True
    assert raised


def test_alembic_upgrade_downgrade_smoke(tmp_path):
    from alembic import command

    from scalify_calling.db import alembic_config, create_db_engine

    url = "sqlite:///" + (tmp_path / "migrate.db").resolve().as_posix()
    engine = create_db_engine(url)
    cfg = alembic_config(url)
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        tables = {row[0] for row in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "leads" in tables
    assert "suppressions" in tables
    assert "jobs" in tables
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_timestamps_are_stored_in_utc(app):
    before = datetime.now(timezone.utc) - timedelta(seconds=2)
    lead_id = add_lead(app)
    after = datetime.now(timezone.utc) + timedelta(seconds=2)
    with app.state.session_factory() as session:
        from scalify_calling.models import Lead

        created = as_utc(session.get(Lead, lead_id).created_at)
    assert created is not None
    assert before <= created <= after


def test_csrf_and_template_escaping(client, app):
    rejected = client.post("/leads", data={"name": "Nope", "phone": "+12015550123"})
    assert rejected.status_code == 403
    lead_id = add_lead(app, name="<script>alert(1)</script>")
    page = client.get(f"/leads/{lead_id}")
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text
    assert "<script>alert(1)</script>" not in page.text
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["mode"] == "simulation"
    assert "test-key" not in health.text
    assert "RETELL_API_KEY" not in health.text


def test_cross_site_origin_is_blocked(client, app):
    lead_id = add_lead(app)
    page = client.get(f"/leads/{lead_id}")
    from tests.conftest import csrf_token

    response = client.post(
        f"/leads/{lead_id}/simulate",
        data={"csrf_token": csrf_token(page.text), "scenario": "busy", "client_token": "z" * 32},
        headers={"origin": "https://evil.example"},
    )
    assert response.status_code == 403
    with app.state.session_factory() as session:
        assert session.query(CallAttempt).count() == 0
