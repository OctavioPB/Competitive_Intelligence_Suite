import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from config import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env")

_SCHEMA_PATH = Path(__file__).parent / "schema.sql"
_DEMO_DB_NAME = "rivalsense_demo.db"
_DEFAULT_DB_NAME = "rivalsense.db"


def _db_path() -> Path:
    """Return the active database path, switching to demo DB when DEMO_MODE=true.

    Read at call time (not import time). Relative paths resolve against the
    repo root; a ``sqlite:///`` prefix on DATABASE_URL is tolerated.
    """
    if os.getenv("DEMO_MODE", "false").lower() == "true":
        return PROJECT_ROOT / _DEMO_DB_NAME

    raw = os.getenv("DATABASE_URL") or _DEFAULT_DB_NAME
    path = Path(raw.removeprefix("sqlite:///"))
    return path if path.is_absolute() else PROJECT_ROOT / path


def get_conn() -> sqlite3.Connection:
    """Return a SQLite connection with row_factory set to sqlite3.Row.

    The caller owns the connection and must close it.
    """
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def query_df(sql: str, params: tuple | dict = ()) -> pd.DataFrame:
    """Execute a SELECT and return results as a DataFrame.

    Args:
        sql: SQL SELECT statement.
        params: Positional (tuple) or named (dict) parameters for the query.

    Returns:
        DataFrame with query results; empty DataFrame if no rows match.
    """
    # sqlite3's own context manager only commits — closing() releases the handle.
    with closing(get_conn()) as conn:
        return pd.read_sql_query(sql, conn, params=params)


def query_rows(sql: str, params: tuple | dict = ()) -> list[dict]:
    """Execute a SELECT and return plain dicts.

    Unlike query_df, NULL stays None: pandas turns an all-NULL column into NaN,
    which is truthy, "is not None" and not valid JSON.
    """
    with closing(get_conn()) as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def execute(sql: str, params: tuple = ()) -> None:
    """Execute a single write statement (INSERT, UPDATE, DELETE).

    Args:
        sql: SQL write statement.
        params: Positional parameters.
    """
    with closing(get_conn()) as conn, conn:
        conn.execute(sql, params)


def executemany(sql: str, params_list: list[tuple]) -> int:
    """Execute a write statement for multiple rows in one transaction.

    Args:
        sql: SQL write statement with placeholders.
        params_list: List of parameter tuples, one per row.

    Returns:
        Number of rows actually inserted/updated/deleted.
    """
    with closing(get_conn()) as conn, conn:
        return conn.executemany(sql, params_list).rowcount


# Author ids written by ingestion/fixtures.py and scripts/seed_demo_db.py. Used
# once, to flag sample rows in databases created before is_synthetic existed.
_SYNTHETIC_AUTHOR_PATTERNS = (
    "fixture_user_%",
    "NewsSource_%",
    "baseline_boost_%",
    "badweek_%",
    "newsapi_outage_%",
)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring databases created by older schema versions up to date.

    CREATE TABLE IF NOT EXISTS never alters an existing table, so columns added
    later are applied here. Each step is idempotent.
    """
    _copy_old_leads(conn)

    if "reason_source" not in _columns(conn, "deals"):
        conn.execute("ALTER TABLE deals ADD COLUMN reason_source TEXT NOT NULL DEFAULT 'rep'")
        conn.execute("ALTER TABLE deals ADD COLUMN buyer_reason_category TEXT")
        conn.execute("ALTER TABLE deals ADD COLUMN buyer_reason_text TEXT")

    if "is_synthetic" not in _columns(conn, "reviews"):
        conn.execute("ALTER TABLE reviews ADD COLUMN is_synthetic INTEGER NOT NULL DEFAULT 0")
        where = " OR ".join("author_id LIKE ?" for _ in _SYNTHETIC_AUTHOR_PATTERNS)
        conn.execute(f"UPDATE reviews SET is_synthetic = 1 WHERE {where}", _SYNTHETIC_AUTHOR_PATTERNS)

    if "is_synthetic" not in _columns(conn, "digests"):
        conn.execute("ALTER TABLE digests ADD COLUMN is_synthetic INTEGER NOT NULL DEFAULT 0")

    if "is_synthetic" not in _columns(conn, "processed_reviews"):
        conn.execute(
            "ALTER TABLE processed_reviews ADD COLUMN is_synthetic INTEGER NOT NULL DEFAULT 0"
        )
        conn.execute(
            """
            UPDATE processed_reviews SET is_synthetic = (
                SELECT r.is_synthetic FROM reviews r WHERE r.id = processed_reviews.review_id
            )
            WHERE review_id IN (SELECT id FROM reviews WHERE is_synthetic = 1)
            """
        )


def _set_aside_old_leads(conn: sqlite3.Connection) -> None:
    """Leads used to be keyed by post URL; move that table away so the new one is created."""
    columns = _columns(conn, "prospect_leads")
    if columns and "id" not in columns:
        conn.execute("DROP INDEX IF EXISTS idx_leads_status")
        conn.execute("ALTER TABLE prospect_leads RENAME TO prospect_leads_old")


def _copy_old_leads(conn: sqlite3.Connection) -> None:
    """Second half of the move. Safe to repeat if the first attempt was interrupted."""
    if not _columns(conn, "prospect_leads_old"):
        return
    kept = ("post_url, username, competitor_name, created_at, urgency_score, complaint_summary, company_signals, "
            "suggested_angle, status, note, first_seen, last_seen, status_changed_at, is_synthetic")
    conn.execute(
        f"INSERT OR IGNORE INTO prospect_leads (source, external_id, {kept}) "
        f"SELECT 'reddit', post_url, {kept} FROM prospect_leads_old"
    )
    # Earlier stages were never recorded; start the history from where each lead is.
    conn.execute(
        """
        INSERT INTO lead_stage_history (lead_id, stage, changed_at)
        SELECT id, status, COALESCE(status_changed_at, first_seen) FROM prospect_leads
        WHERE id NOT IN (SELECT lead_id FROM lead_stage_history)
        """
    )
    conn.execute("DROP TABLE prospect_leads_old")


def init_schema() -> None:
    """Create all tables and indexes from schema.sql, then apply migrations."""
    with closing(get_conn()) as conn, conn:
        _set_aside_old_leads(conn)
        had_index = bool(_columns(conn, "review_fts"))
        conn.executescript(_SCHEMA_PATH.read_text(encoding="utf-8"))
        _migrate(conn)
        if not had_index:       # reviews stored before the index existed
            conn.execute("INSERT INTO review_fts (review_fts) VALUES ('rebuild')")
