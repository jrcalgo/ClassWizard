"""Cookie sessions: a random token in an httpOnly cookie, only its keyed hash stored."""

from __future__ import annotations

import secrets
import sys
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, Response

from backend.accounts import db
from backend.accounts.activity import client_info
from backend.accounts.crypto import DecryptionError, lookup_hash, open_, seal, user_key
from backend.accounts.settings import SESSION_COOKIE, SESSION_DAYS, secure_cookies

_SLIDE_AFTER = timedelta(hours=1)

USER_COLUMNS = (
    "u.id, u.key_salt, u.email_enc, u.display_name_enc, u.email_verified_at, u.created_at, "
    "u.password_hash IS NOT NULL AS has_password, u.google_sub_hash IS NOT NULL AS google_linked"
)


def token_hash(token: str) -> bytes:
    return lookup_hash("session", token)


def load_user(row: dict | None) -> dict | None:
    """Decrypt a users row (selected with USER_COLUMNS) into the in-memory user."""
    if row is None:
        return None
    key = user_key(row["key_salt"])
    uid = str(row["id"])
    return {
        "id": row["id"],
        "key": key,
        "email": open_(key, row["email_enc"], f"users:email:{uid}"),
        "display_name": open_(key, row["display_name_enc"], f"users:display_name:{uid}"),
        "email_verified_at": row["email_verified_at"],
        "created_at": row["created_at"],
        "has_password": bool(row["has_password"]),
        "google_linked": bool(row["google_linked"]),
    }


def user_by_id(conn, user_id) -> dict | None:
    return load_user(conn.execute(f"SELECT {USER_COLUMNS} FROM users u WHERE u.id = %s", (user_id,)).fetchone())


def public_user(user: dict) -> dict:
    """The user fields the frontend may see."""
    return {
        "id": str(user["id"]),
        "email": user["email"],
        "display_name": user.get("display_name"),
        "email_verified": user.get("email_verified_at") is not None,
        "has_password": bool(user.get("has_password")),
        "google_linked": bool(user.get("google_linked")),
        "created_at": user["created_at"].isoformat() if user.get("created_at") else None,
    }


def create_session(conn, user: dict, request: Request | None) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute(
        """
        INSERT INTO user_sessions (user_id, token_hash, client_enc, expires_at)
        VALUES (%s, %s, %s, now() + make_interval(days => %s))
        """,
        (
            user["id"],
            token_hash(token),
            seal(user["key"], client_info(request), f"user_sessions:client:{user['id']}"),
            SESSION_DAYS,
        ),
    )
    conn.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (user["id"],))
    return token


def set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        secure=secure_cookies(),
        samesite="lax",
        path="/",
    )


def clear_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax", secure=secure_cookies())


def lookup(conn, token: str) -> dict | None:
    row = conn.execute(
        f"""
        SELECT {USER_COLUMNS}, s.id AS session_row
        FROM user_sessions s JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = %s AND s.expires_at > now()
        """,
        (token_hash(token),),
    ).fetchone()
    if row is None:
        return None
    # Sliding expiry, written at most once an hour per session.
    conn.execute(
        """
        UPDATE user_sessions
        SET last_seen_at = now(), expires_at = now() + make_interval(days => %s)
        WHERE id = %s AND last_seen_at < now() - %s
        """,
        (SESSION_DAYS, row["session_row"], _SLIDE_AFTER),
    )
    return load_user(row)


def revoke(conn, token: str) -> None:
    conn.execute("DELETE FROM user_sessions WHERE token_hash = %s", (token_hash(token),))


def revoke_all(conn, user_id, keep_token: str | None = None) -> None:
    if keep_token:
        conn.execute(
            "DELETE FROM user_sessions WHERE user_id = %s AND token_hash <> %s",
            (user_id, token_hash(keep_token)),
        )
    else:
        conn.execute("DELETE FROM user_sessions WHERE user_id = %s", (user_id,))


def current_user_optional(request: Request) -> dict | None:
    """The signed-in user, or None. Never fails the request: storage errors degrade
    to anonymous so the core planning flow keeps working."""
    if hasattr(request.state, "cw_user"):
        return request.state.cw_user
    user = None
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        try:
            with db.connect() as conn:
                user = lookup(conn, token)
        except (Exception, DecryptionError) as exc:
            print(f"session lookup failed: {exc!r}", file=sys.stderr)
            user = None
    request.state.cw_user = user
    return user


def require_user(user: dict | None = Depends(current_user_optional)) -> dict:
    if user is None:
        raise HTTPException(status_code=401, detail="sign in required")
    return user
