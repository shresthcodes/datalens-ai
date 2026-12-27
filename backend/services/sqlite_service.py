import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

from utils.session import DATABASES_DIR, get_db_path, is_valid_session_id

logger = logging.getLogger("datalens")

SESSIONS_DB_PATH = os.path.join(DATABASES_DIR, "sessions.db")
SESSION_TTL_HOURS = float(os.getenv("SESSION_TTL_HOURS", "24"))
QUERY_TIMEOUT_SECONDS = float(os.getenv("QUERY_TIMEOUT_SECONDS", "5"))


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def init_sessions_db():
    conn = sqlite3.connect(SESSIONS_DB_PATH)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id      TEXT PRIMARY KEY,
                filename        TEXT NOT NULL,
                table_name      TEXT NOT NULL,
                created_at      TEXT NOT NULL,
                row_count       INTEGER,
                column_count    INTEGER,
                db_path         TEXT NOT NULL,
                date_columns    TEXT
            )
        """)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
        if "date_columns" not in columns:  # migration for databases created by older versions
            conn.execute("ALTER TABLE sessions ADD COLUMN date_columns TEXT")
        conn.commit()
    finally:
        conn.close()


def register_session(session_id: str, filename: str, table_name: str, row_count: int,
                     column_count: int, date_columns: list[str]):
    init_sessions_db()
    conn = sqlite3.connect(SESSIONS_DB_PATH)
    try:
        conn.execute("""
            INSERT OR REPLACE INTO sessions
                (session_id, filename, table_name, created_at, row_count, column_count, db_path, date_columns)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (session_id, filename, table_name, datetime.now(timezone.utc).isoformat(), row_count,
              column_count, get_db_path(session_id), json.dumps(date_columns)))
        conn.commit()
    finally:
        conn.close()


def get_session(session_id: str) -> dict | None:
    """Session metadata, or None if the id is malformed, unknown, or its database file is gone."""
    if not is_valid_session_id(session_id):
        return None
    init_sessions_db()
    conn = sqlite3.connect(SESSIONS_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    finally:
        conn.close()
    if not row or not os.path.exists(get_db_path(session_id)):
        return None
    sess = dict(row)
    try:
        sess["date_columns"] = json.loads(sess.get("date_columns") or "[]")
    except (TypeError, ValueError):
        sess["date_columns"] = []
    return sess


def save_df_to_sqlite(df: pd.DataFrame, session_id: str, table_name: str) -> str:
    db_path = get_db_path(session_id)
    conn = sqlite3.connect(db_path)
    try:
        df.to_sql(table_name, conn, if_exists="replace", index=True, index_label="index")
    finally:
        conn.close()
    return db_path


def execute_query(session_id: str, query: str, max_rows: int | None = None,
                  timeout_seconds: float | None = None) -> pd.DataFrame:
    """
    Runs a query on the session's database through a READ-ONLY connection, so even a query that
    slipped past the keyword check cannot change data. Optional row cap and time limit.
    """
    db_path = get_db_path(session_id)
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"Database for session {session_id} does not exist.")

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        if timeout_seconds:
            deadline = time.monotonic() + timeout_seconds
            # Returning a truthy value aborts the running statement ("interrupted").
            conn.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        cursor = conn.execute(query)
        columns = [d[0] for d in cursor.description] if cursor.description else []
        rows = cursor.fetchmany(max_rows) if max_rows else cursor.fetchall()
        return pd.DataFrame.from_records(rows, columns=columns)
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            raise TimeoutError(f"Query took longer than {timeout_seconds:.0f}s and was stopped.") from e
        raise
    finally:
        conn.close()


def read_table(session_id: str, table_name: str) -> pd.DataFrame:
    return execute_query(session_id, f"SELECT * FROM {quote_identifier(table_name)}")


def cleanup_expired_sessions() -> int:
    """Deletes uploaded data older than SESSION_TTL_HOURS so the disk does not fill up. Returns count removed."""
    from services.vector_service import delete_vectors  # local import avoids a cycle

    init_sessions_db()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=SESSION_TTL_HOURS)).isoformat()
    conn = sqlite3.connect(SESSIONS_DB_PATH)
    try:
        # created_at from older versions has no timezone; those still compare correctly as ISO strings
        expired = [r[0] for r in conn.execute("SELECT session_id FROM sessions WHERE created_at < ?", (cutoff,))]
        for session_id in expired:
            try:
                os.remove(get_db_path(session_id))
            except FileNotFoundError:
                pass
            except OSError as e:
                logger.warning("Could not delete database for %s: %s", session_id, e)
                continue
            delete_vectors(session_id)
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        conn.commit()
    finally:
        conn.close()
    return len(expired)
