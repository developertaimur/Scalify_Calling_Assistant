from sqlalchemy import create_engine, text

from scalify_calling.config import load_settings

s = load_settings()
engine = create_engine(s.database_url)
with engine.connect() as conn:
    print("lock", list(conn.execute(text("select id, call_attempt_id from live_call_lock"))))
    rows = conn.execute(
        text(
            "select id, lead_id, technical_status, disconnection_reason, "
            "error_category, error_detail, from_number, to_number "
            "from call_attempts order by id desc limit 8"
        )
    )
    for row in rows:
        print(dict(row._mapping))
