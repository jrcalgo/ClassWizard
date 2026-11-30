"""Per-user activity log (sign-ins, uploads, searches, questions), encrypted per user."""

from __future__ import annotations

from fastapi import Request


def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else None


def user_agent(request: Request | None) -> str | None:
    if request is None:
        return None
    return (request.headers.get("user-agent") or "")[:300] or None


def client_info(request: Request | None) -> dict:
    return {"ip": client_ip(request), "user_agent": user_agent(request)}


def log_event(conn, user: dict, event: str, detail: dict | None = None, request: Request | None = None) -> None:
    from backend.accounts.crypto import seal

    conn.execute(
        "INSERT INTO activity_log (user_id, data_enc) VALUES (%s, %s)",
        (
            user["id"],
            seal(
                user["key"],
                {"event": event, "detail": detail or {}, **client_info(request)},
                f"activity_log:data:{user['id']}",
            ),
        ),
    )
