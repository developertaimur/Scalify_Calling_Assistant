"""SQLite engine setup: foreign keys, WAL, busy timeout, and Alembic upgrades."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from scalify_calling.config import PROJECT_ROOT
from scalify_calling.models import Base, LiveCallLock


def create_db_engine(database_url: str) -> Engine:
    engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _sqlite_connect(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    @event.listens_for(engine, "begin")
    def _sqlite_begin(connection) -> None:  # type: ignore[no-untyped-def]
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def alembic_config(database_url: str) -> Config:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def run_migrations(database_url: str) -> None:
    command.upgrade(alembic_config(database_url), "head")


def init_db(engine: Engine, session_factory: sessionmaker[Session]) -> None:
    """Apply Alembic migrations when possible; fall back to create_all for empty test DBs."""
    try:
        run_migrations(str(engine.url))
    except Exception:
        Base.metadata.create_all(engine)
    with session_factory() as session:
        if session.get(LiveCallLock, 1) is None:
            session.add(LiveCallLock(id=1, call_attempt_id=None))
            session.commit()


def sqlite_status(engine: Engine) -> dict[str, object]:
    with engine.connect() as connection:
        foreign_keys = connection.exec_driver_sql("PRAGMA foreign_keys").scalar()
        journal_mode = connection.exec_driver_sql("PRAGMA journal_mode").scalar()
        busy_timeout = connection.exec_driver_sql("PRAGMA busy_timeout").scalar()
        try:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        except Exception:
            version = None
    return {
        "foreign_keys": foreign_keys,
        "journal_mode": str(journal_mode).lower() if journal_mode is not None else "",
        "busy_timeout": busy_timeout,
        "alembic_version": version,
    }
