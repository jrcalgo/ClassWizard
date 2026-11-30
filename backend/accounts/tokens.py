"""Single-use email tokens for address verification and password reset."""

from __future__ import annotations

import secrets
from datetime import timedelta

from backend.accounts.crypto import lookup_hash

TTL = {"verify": timedelta(hours=48), "reset": timedelta(hours=1)}


def _token_hash(purpose: str, token: str) -> bytes:
    return lookup_hash(f"email-token:{purpose}", token)


def _purpose_hash(user_id, purpose: str) -> bytes:
    return lookup_hash("email-token-owner", f"{user_id}:{purpose}")


def issue(conn, user_id, purpose: str) -> str:
    """Create a token; earlier unused tokens of the same purpose stop working."""
    token = secrets.token_urlsafe(32)
    owner = _purpose_hash(user_id, purpose)
    conn.execute("UPDATE email_tokens SET used_at = now() WHERE purpose_hash = %s AND used_at IS NULL", (owner,))
    conn.execute(
        """
        INSERT INTO email_tokens (token_hash, purpose_hash, user_id, expires_at)
        VALUES (%s, %s, %s, now() + %s)
        """,
        (_token_hash(purpose, token), owner, user_id, TTL[purpose]),
    )
    return token


def consume(conn, token: str, purpose: str):
    """Mark the token used and return its user id, or None if invalid, expired or used."""
    if not token or len(token) > 200:
        return None
    row = conn.execute(
        """
        UPDATE email_tokens SET used_at = now()
        WHERE token_hash = %s AND used_at IS NULL AND expires_at > now()
        RETURNING user_id
        """,
        (_token_hash(purpose, token),),
    ).fetchone()
    return row["user_id"] if row else None
