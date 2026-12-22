"""Personal access tokens for the MCP server (ADR 0010).

A token acts for the user who made it, only on ``TOKEN_PATHS``. Like sessions,
only its SHA-256 is stored, and it stops working when it expires, when it is
revoked, and when the user's password changes or account is removed.
"""

from __future__ import annotations

import secrets
from contextlib import closing
from datetime import timedelta
from typing import Any

from database.db import get_conn, init_schema
from modules.auth import UserError, _iso, _now, _public, _record_failure, _throttled, _token_hash

PREFIX = "rsp_"
MAX_TOKENS = 10
LIFETIMES = (30, 90, 365)       # days

# Every other route refuses tokens. "GET" alone is not a safe rule: some GET routes
# write (GET /api/prospects/demo stores leads). Add a path here only after checking
# that it changes nothing and calls no outside service.
TOKEN_PATHS = frozenset({
    "/api/battlecard",
    "/api/pain-points",
    "/api/reviews",
    "/api/reviews/search",
    "/api/changes",
    "/api/alerts/history",
    "/api/meta/data-status",
})


def token_allowed(method: str, path: str) -> bool:
    return method == "GET" and path in TOKEN_PATHS


def create_token(user_id: int, name: str, days: int) -> tuple[str, dict[str, Any]]:
    """Returns (token, its public row). The token itself is never shown again."""
    name = name.strip()
    if not 1 <= len(name) <= 60:
        raise UserError("Name: 1–60 characters")
    if days not in LIFETIMES:
        raise UserError(f"Lifetime must be one of {LIFETIMES} days")
    init_schema()
    token = PREFIX + secrets.token_urlsafe(32)
    now = _now()
    with closing(get_conn()) as conn, conn:
        conn.execute("DELETE FROM api_tokens WHERE user_id = ? AND expires_at < ?", (user_id, _iso(now)))
        count = conn.execute("SELECT COUNT(*) FROM api_tokens WHERE user_id = ?", (user_id,)).fetchone()[0]
        if count >= MAX_TOKENS:
            raise UserError(f"At most {MAX_TOKENS} tokens. Revoke one first.")
        cur = conn.execute(
            "INSERT INTO api_tokens (user_id, name, token_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, name, _token_hash(token), _iso(now), _iso(now + timedelta(days=days))),
        )
    return token, next(t for t in list_tokens(user_id) if t["id"] == cur.lastrowid)


def list_tokens(user_id: int) -> list[dict[str, Any]]:
    with closing(get_conn()) as conn:
        rows = conn.execute(
            "SELECT id, name, created_at, expires_at, last_used FROM api_tokens WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    return [{**dict(r), "expired": r["expires_at"] <= _iso(_now())} for r in rows]


def revoke_token(user_id: int, token_id: int) -> None:
    """Users revoke only their own tokens."""
    with closing(get_conn()) as conn, conn:
        found = conn.execute("DELETE FROM api_tokens WHERE id = ? AND user_id = ?", (token_id, user_id)).rowcount
    if not found:
        raise KeyError(token_id)


def user_for_api_token(token: str, client: str = "") -> tuple[dict[str, Any] | None, bool]:
    """(user, throttled). A valid token always works; repeated bad ones from an address are throttled."""
    now = _now()
    with closing(get_conn()) as conn, conn:
        row = conn.execute(
            "SELECT u.*, t.id AS token_id, t.last_used FROM api_tokens t JOIN users u ON u.id = t.user_id "
            "WHERE t.token_hash = ? AND t.expires_at > ?", (_token_hash(token), _iso(now)),
        ).fetchone()
        if row is not None:
            today = now.date().isoformat()
            if row["last_used"] != today:       # one write a day, not one per request
                conn.execute("UPDATE api_tokens SET last_used = ? WHERE id = ?", (today, row["token_id"]))
            return _public(row), False
    # Counted apart from password failures, so a stale token cannot lock anyone out of signing in.
    keys = [f"token-client:{client}"]
    if _throttled(keys):
        return None, True
    _record_failure(keys)
    return None, False
