"""HTTP routes for accounts, saved searches and runtime config.

nginx serves the frontend and proxies /api/* here with the /api prefix removed,
so these paths are what the backend sees.

Account data lives in the separate accounts database and is encrypted per user
(backend/accounts/crypto.py). DegreeWorks audits are never stored: a saved
search keeps the careers, preferences, recommended courses and chat only.
"""

from __future__ import annotations

import re
import sys
import time
import uuid
from datetime import datetime

import psycopg
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from backend.accounts import db, google, mailer, ratelimit, tokens
from backend.accounts.activity import client_ip, log_event
from backend.accounts.crypto import DecryptionError, lookup_hash, new_salt, normal_email, open_, seal, user_key
from backend.accounts.keys import available as keys_available
from backend.accounts.passwords import hash_password, needs_rehash, password_problem, verify_password
from backend.accounts.sessions import (
    clear_cookie,
    create_session,
    current_user_optional,
    public_user,
    require_user,
    revoke,
    revoke_all,
    set_cookie,
    user_by_id,
)
from backend.accounts.settings import (
    OAUTH_COOKIE,
    SESSION_COOKIE,
    chat_mode,
    google_client,
    public_base_url,
    secure_cookies,
)

config_router = APIRouter()
auth_router = APIRouter(prefix="/auth")
me_router = APIRouter(prefix="/me")

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MAX_EMAIL = 254
_STORAGE_ERRORS = (psycopg.Error, DecryptionError)


def _error(detail: str, status: int) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status)


def _unavailable() -> JSONResponse:
    return _error("account storage unavailable", 503)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _valid_email(email: str) -> str | None:
    email = (email or "").strip()
    if len(email) > _MAX_EMAIL or not _EMAIL.fullmatch(email):
        return None
    return email


def _email_hash(email: str) -> bytes:
    return lookup_hash("email", normal_email(email))


def _google_hash(sub: str) -> bytes:
    return lookup_hash("google-sub", sub)


# --------------------------------------------------------------------------- config

_accounts_ok: tuple[float, bool] = (0.0, False)


def accounts_enabled() -> bool:
    """Keys present and the accounts database answering; re-checked every 30 s."""
    global _accounts_ok
    checked, ok = _accounts_ok
    if time.monotonic() - checked < 30:
        return ok
    ok = keys_available()
    if ok:
        try:
            with db.connect() as conn:
                conn.execute("SELECT 1 FROM users LIMIT 1")
        except Exception:
            ok = False
    _accounts_ok = (time.monotonic(), ok)
    return ok


@config_router.get("/config")
def get_config():
    """Runtime switches the frontend needs."""
    enabled = accounts_enabled()
    return {
        "chat_mode": chat_mode(),
        "accounts_enabled": enabled,
        "google_enabled": enabled and google_client() is not None,
        "email_enabled": mailer.enabled(),
    }


# --------------------------------------------------------------------------- users


def _new_user(conn, email: str, *, password: str | None = None, google_sub: str | None = None,
              display_name: str | None = None, verified: bool = False) -> dict:
    user_id = uuid.uuid4()
    salt = new_salt()
    key = user_key(salt)
    uid = str(user_id)
    conn.execute(
        """
        INSERT INTO users (id, key_salt, email_hash, email_enc, password_hash, google_sub_hash,
                           display_name_enc, email_verified_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END)
        """,
        (
            user_id,
            salt,
            _email_hash(email),
            seal(key, email, f"users:email:{uid}"),
            hash_password(password) if password else None,
            _google_hash(google_sub) if google_sub else None,
            seal(key, display_name, f"users:display_name:{uid}") if display_name else None,
            verified,
        ),
    )
    return user_by_id(conn, user_id)


def _signed_in(conn, request: Request, user: dict, status: int = 200) -> JSONResponse:
    token = create_session(conn, user, request)
    response = JSONResponse({"user": public_user(user_by_id(conn, user["id"]))}, status_code=status)
    set_cookie(response, token)
    return response


# --------------------------------------------------------------------------- auth


class Credentials(BaseModel):
    email: str
    password: str


class TokenBody(BaseModel):
    token: str


class EmailBody(BaseModel):
    email: str


class ResetBody(BaseModel):
    token: str
    password: str


class ChangePasswordBody(BaseModel):
    current_password: str | None = None
    new_password: str


@auth_router.post("/signup")
def signup(body: Credentials, request: Request):
    if not ratelimit.allow("signup", client_ip(request) or "?", 10, 3600):
        return _error("Too many sign-up attempts. Try again later.", 429)
    email = _valid_email(body.email)
    if email is None:
        return _error("Enter a valid email address.", 422)
    problem = password_problem(body.password)
    if problem:
        return _error(problem, 422)
    exists = "An account with this email already exists. Sign in instead."
    try:
        with db.connect() as conn:
            if conn.execute("SELECT 1 FROM users WHERE email_hash = %s", (_email_hash(email),)).fetchone():
                return _error(exists, 409)
            user = _new_user(conn, email, password=body.password)
            verify_token = tokens.issue(conn, user["id"], "verify")
            log_event(conn, user, "sign_up", {"method": "password"}, request)
            response = _signed_in(conn, request, user, status=201)
    except psycopg.errors.UniqueViolation:  # lost a race with a simultaneous signup
        return _error(exists, 409)
    except _STORAGE_ERRORS:
        return _unavailable()
    mailer.send_verification(email, verify_token)
    return response


@auth_router.post("/login")
def login(body: Credentials, request: Request):
    email = (body.email or "").strip()
    if not ratelimit.allow("login-ip", client_ip(request) or "?", 30, 900) or not ratelimit.allow(
        "login-email", normal_email(email), 10, 900
    ):
        return _error("Too many sign-in attempts. Wait a few minutes and try again.", 429)
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT id, password_hash FROM users WHERE email_hash = %s", (_email_hash(email),)
            ).fetchone()
            if row is None or not verify_password(body.password, row["password_hash"]):
                return _error("Incorrect email or password.", 401)
            if needs_rehash(row["password_hash"]):
                conn.execute(
                    "UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(body.password), row["id"])
                )
            user = user_by_id(conn, row["id"])
            log_event(conn, user, "sign_in", {"method": "password"}, request)
            return _signed_in(conn, request, user)
    except _STORAGE_ERRORS:
        return _unavailable()


@auth_router.post("/logout")
def logout(request: Request, user: dict | None = Depends(current_user_optional)):
    token = request.cookies.get(SESSION_COOKIE)
    try:
        with db.connect() as conn:
            if token:
                revoke(conn, token)
            if user is not None:
                log_event(conn, user, "sign_out", {}, request)
    except _STORAGE_ERRORS:
        pass
    response = Response(status_code=204)
    clear_cookie(response)
    return response


@auth_router.get("/me")
def me(user: dict | None = Depends(current_user_optional)):
    """The signed-in user, or {"user": null} for anonymous visitors."""
    return {"user": public_user(user) if user else None}


@auth_router.post("/verify")
def verify_email(body: TokenBody, request: Request):
    try:
        with db.connect() as conn:
            user_id = tokens.consume(conn, body.token, "verify")
            if user_id is None:
                return _error("This verification link is invalid or has expired.", 400)
            conn.execute(
                "UPDATE users SET email_verified_at = coalesce(email_verified_at, now()) WHERE id = %s", (user_id,)
            )
            user = user_by_id(conn, user_id)
            log_event(conn, user, "email_verified", {}, request)
            return {"user": public_user(user)}
    except _STORAGE_ERRORS:
        return _unavailable()


@auth_router.post("/verify/resend")
def resend_verification(request: Request, user: dict = Depends(require_user)):
    if user["email_verified_at"] is not None:
        return Response(status_code=204)
    if not mailer.enabled():
        return _error("Email is not configured on this server.", 503)
    if not ratelimit.allow("verify-resend", str(user["id"]), 5, 3600):
        return _error("Too many emails sent. Try again later.", 429)
    try:
        with db.connect() as conn:
            token = tokens.issue(conn, user["id"], "verify")
    except _STORAGE_ERRORS:
        return _unavailable()
    if not mailer.send_verification(user["email"], token):
        return _error("The email could not be sent.", 503)
    return Response(status_code=204)


@auth_router.post("/password/forgot")
def forgot_password(body: EmailBody, request: Request):
    """Always 204, so the response never reveals whether an account exists."""
    email = (body.email or "").strip()
    if not mailer.enabled():
        return _error("Email is not configured on this server.", 503)
    if not ratelimit.allow("forgot-ip", client_ip(request) or "?", 10, 3600) or not ratelimit.allow(
        "forgot-email", normal_email(email), 3, 3600
    ):
        return Response(status_code=204)
    try:
        with db.connect() as conn:
            row = conn.execute("SELECT id FROM users WHERE email_hash = %s", (_email_hash(email),)).fetchone()
            user = user_by_id(conn, row["id"]) if row else None
            token = tokens.issue(conn, user["id"], "reset") if user else None
            if user:
                log_event(conn, user, "password_reset_requested", {}, request)
    except _STORAGE_ERRORS:
        return _unavailable()
    if user and token:
        mailer.send_password_reset(user["email"], token)
    return Response(status_code=204)


@auth_router.post("/password/reset")
def reset_password(body: ResetBody, request: Request):
    problem = password_problem(body.password)
    if problem:
        return _error(problem, 422)
    try:
        with db.connect() as conn:
            user_id = tokens.consume(conn, body.token, "reset")
            if user_id is None:
                return _error("This reset link is invalid or has expired.", 400)
            # Receiving the email proves the address, so it counts as verified too.
            conn.execute(
                """
                UPDATE users SET password_hash = %s, email_verified_at = coalesce(email_verified_at, now())
                WHERE id = %s
                """,
                (hash_password(body.password), user_id),
            )
            revoke_all(conn, user_id)
            log_event(conn, user_by_id(conn, user_id), "password_reset", {}, request)
    except _STORAGE_ERRORS:
        return _unavailable()
    response = Response(status_code=204)
    clear_cookie(response)
    return response


@auth_router.post("/password/change")
def change_password(body: ChangePasswordBody, request: Request, user: dict = Depends(require_user)):
    problem = password_problem(body.new_password)
    if problem:
        return _error(problem, 422)
    try:
        with db.connect() as conn:
            stored = conn.execute("SELECT password_hash FROM users WHERE id = %s", (user["id"],)).fetchone()[
                "password_hash"
            ]
            if stored is not None and not verify_password(body.current_password or "", stored):
                return _error("Current password is incorrect.", 401)
            conn.execute(
                "UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(body.new_password), user["id"])
            )
            revoke_all(conn, user["id"], keep_token=request.cookies.get(SESSION_COOKIE))
            log_event(conn, user, "password_change", {}, request)
            return {"user": public_user(user_by_id(conn, user["id"]))}
    except _STORAGE_ERRORS:
        return _unavailable()


@auth_router.get("/google/login")
def google_login():
    if google_client() is None or not accounts_enabled():
        return _error("Google sign-in is not configured.", 404)
    state, cookie = google.new_state()
    response = RedirectResponse(google.authorization_url(state), status_code=302)
    response.set_cookie(
        OAUTH_COOKIE, cookie, max_age=600, httponly=True, secure=secure_cookies(), samesite="lax", path="/"
    )
    return response


def _login_redirect(error: str) -> RedirectResponse:
    response = RedirectResponse(f"{public_base_url()}/login?error={error}", status_code=302)
    response.delete_cookie(OAUTH_COOKIE, path="/")
    return response


@auth_router.get("/google/callback")
def google_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    if error or not code:
        return _login_redirect("google_cancelled")
    if not google.state_matches(state, request.cookies.get(OAUTH_COOKIE)):
        return _login_redirect("google_state")
    try:
        profile = google.fetch_profile(code)
    except Exception as exc:
        print(f"google sign-in failed: {exc!r}", file=sys.stderr)
        return _login_redirect("google")
    email_verified = bool(profile.get("email_verified"))
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT id FROM users WHERE google_sub_hash = %s", (_google_hash(profile["sub"]),)
            ).fetchone()
            event = "sign_in"
            if row is None:
                row = conn.execute(
                    "SELECT id FROM users WHERE email_hash = %s", (_email_hash(profile["email"]),)
                ).fetchone()
                if row is not None:
                    if not email_verified:
                        return _login_redirect("google_unverified")
                    conn.execute(
                        """
                        UPDATE users SET google_sub_hash = %s,
                            email_verified_at = coalesce(email_verified_at, now())
                        WHERE id = %s
                        """,
                        (_google_hash(profile["sub"]), row["id"]),
                    )
                    user = user_by_id(conn, row["id"])
                    if not user["display_name"] and profile.get("name"):
                        conn.execute(
                            "UPDATE users SET display_name_enc = %s WHERE id = %s",
                            (seal(user["key"], profile["name"], f"users:display_name:{user['id']}"), user["id"]),
                        )
                else:
                    user = _new_user(
                        conn,
                        profile["email"],
                        google_sub=profile["sub"],
                        display_name=profile.get("name"),
                        verified=email_verified,
                    )
                    event = "sign_up"
            else:
                user = user_by_id(conn, row["id"])
            log_event(conn, user, event, {"method": "google"}, request)
            token = create_session(conn, user, request)
    except _STORAGE_ERRORS:
        return _login_redirect("server")
    response = RedirectResponse(f"{public_base_url()}/", status_code=302)
    response.delete_cookie(OAUTH_COOKIE, path="/")
    set_cookie(response, token)
    return response


# --------------------------------------------------------------------------- /me


class ProfileBody(BaseModel):
    display_name: str | None = None


class MessageIn(BaseModel):
    role: str
    content: str
    sources: list[dict] | None = None


class MessagesBody(BaseModel):
    messages: list[MessageIn]


@me_router.patch("")
def update_profile(body: ProfileBody, request: Request, user: dict = Depends(require_user)):
    name = (body.display_name or "").strip()[:80] or None
    try:
        with db.connect() as conn:
            conn.execute(
                "UPDATE users SET display_name_enc = %s WHERE id = %s",
                (seal(user["key"], name, f"users:display_name:{user['id']}") if name else None, user["id"]),
            )
            log_event(conn, user, "profile_update", {}, request)
            return {"user": public_user(user_by_id(conn, user["id"]))}
    except _STORAGE_ERRORS:
        return _unavailable()


@me_router.delete("")
def delete_account(user: dict = Depends(require_user)):
    """Delete the account; every search, message, session and log row cascades, and
    the user's key salt goes with it."""
    try:
        with db.connect() as conn:
            conn.execute("DELETE FROM users WHERE id = %s", (user["id"],))
    except _STORAGE_ERRORS:
        return _unavailable()
    response = Response(status_code=204)
    clear_cookie(response)
    return response


def _search_aad(search_id) -> str:
    return f"searches:data:{search_id}"


def _message_aad(search_id) -> str:
    return f"chat_messages:data:{search_id}"


def _search_view(user: dict, row: dict, message_count: int | None = None, with_recommendation: bool = False) -> dict:
    data = open_(user["key"], row["data_enc"], _search_aad(row["id"])) or {}
    view = {
        "id": str(row["id"]),
        "soc_codes": data.get("soc_codes", []),
        "prefs": data.get("prefs", {}),
        "message_count": message_count if message_count is not None else 0,
        "created_at": _iso(row["created_at"]),
    }
    if with_recommendation:
        view["recommendation"] = data.get("recommendation")
    return view


@me_router.get("/searches")
def list_searches(user: dict = Depends(require_user), limit: int = Query(30, ge=1, le=100)):
    try:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT s.id, s.data_enc, s.created_at,
                       (SELECT count(*) FROM chat_messages m WHERE m.search_id = s.id) AS message_count
                FROM searches s WHERE s.user_id = %s ORDER BY s.created_at DESC LIMIT %s
                """,
                (user["id"], limit),
            ).fetchall()
            return {"searches": [_search_view(user, row, row["message_count"]) for row in rows]}
    except _STORAGE_ERRORS:
        return _unavailable()


def _owned_search(conn, user: dict, search_id):
    return conn.execute(
        "SELECT id, data_enc, created_at FROM searches WHERE id = %s AND user_id = %s", (search_id, user["id"])
    ).fetchone()


def _messages(conn, user: dict, search_id) -> list[dict]:
    rows = conn.execute(
        "SELECT data_enc, created_at FROM chat_messages WHERE search_id = %s ORDER BY id", (search_id,)
    ).fetchall()
    out = []
    for row in rows:
        data = open_(user["key"], row["data_enc"], _message_aad(search_id)) or {}
        out.append({**data, "created_at": _iso(row["created_at"])})
    return out


@me_router.get("/searches/{search_id}")
def get_search(search_id: uuid.UUID, user: dict = Depends(require_user)):
    try:
        with db.connect() as conn:
            row = _owned_search(conn, user, search_id)
            if row is None:
                return _error("search not found", 404)
            messages = _messages(conn, user, search_id)
            return {"search": _search_view(user, row, len(messages), with_recommendation=True), "messages": messages}
    except _STORAGE_ERRORS:
        return _unavailable()


@me_router.post("/searches/{search_id}/restore")
def restore_search(search_id: uuid.UUID, request: Request, user: dict = Depends(require_user)):
    """Reopen a saved search: its careers, preferences, recommendations and chat.
    No audit is stored, so the page asks for the PDF again before new questions."""
    try:
        with db.connect() as conn:
            row = _owned_search(conn, user, search_id)
            if row is None:
                return _error("search not found", 404)
            messages = _messages(conn, user, search_id)
            log_event(conn, user, "search_restore", {"search_id": str(search_id)}, request)
            return {"search": _search_view(user, row, len(messages), with_recommendation=True), "messages": messages}
    except _STORAGE_ERRORS:
        return _unavailable()


_MAX_MESSAGES = 10
_MAX_CONTENT = 20_000
_MAX_SOURCES = 25


@me_router.post("/searches/{search_id}/messages")
def append_messages(search_id: uuid.UUID, body: MessagesBody, user: dict = Depends(require_user)):
    """Save chat messages as the page displayed them (seed, answers, fallbacks)."""
    if not body.messages or len(body.messages) > _MAX_MESSAGES:
        return _error(f"send 1 to {_MAX_MESSAGES} messages", 422)
    for message in body.messages:
        if message.role not in {"user", "assistant"}:
            return _error("role must be user or assistant", 422)
        if not message.content.strip() or len(message.content) > _MAX_CONTENT:
            return _error("message content is empty or too long", 422)
        if message.sources is not None and len(message.sources) > _MAX_SOURCES:
            return _error("too many sources", 422)
    try:
        with db.connect() as conn:
            if _owned_search(conn, user, search_id) is None:
                return _error("search not found", 404)
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chat_messages (search_id, data_enc) VALUES (%s, %s)",
                    [
                        (
                            search_id,
                            seal(
                                user["key"],
                                {"role": m.role, "content": m.content, "sources": m.sources},
                                _message_aad(search_id),
                            ),
                        )
                        for m in body.messages
                    ],
                )
    except _STORAGE_ERRORS:
        return _unavailable()
    return Response(status_code=204)


@me_router.delete("/searches/{search_id}")
def delete_search(search_id: uuid.UUID, request: Request, user: dict = Depends(require_user)):
    try:
        with db.connect() as conn:
            deleted = conn.execute(
                "DELETE FROM searches WHERE id = %s AND user_id = %s RETURNING id", (search_id, user["id"])
            ).fetchone()
            if deleted is None:
                return _error("search not found", 404)
            log_event(conn, user, "search_delete", {"search_id": str(search_id)}, request)
    except _STORAGE_ERRORS:
        return _unavailable()
    return Response(status_code=204)


@me_router.get("/activity")
def list_activity(
    user: dict = Depends(require_user),
    before: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=200),
):
    try:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, data_enc, created_at FROM activity_log
                WHERE user_id = %s AND (%s::bigint IS NULL OR id < %s)
                ORDER BY id DESC LIMIT %s
                """,
                (user["id"], before, before, limit + 1),
            ).fetchall()
            more = len(rows) > limit
            rows = rows[:limit]
            events = []
            for r in rows:
                data = open_(user["key"], r["data_enc"], f"activity_log:data:{user['id']}") or {}
                events.append(
                    {
                        "id": r["id"],
                        "event": data.get("event"),
                        "detail": data.get("detail") or {},
                        "ip": data.get("ip"),
                        "user_agent": data.get("user_agent"),
                        "created_at": _iso(r["created_at"]),
                    }
                )
    except _STORAGE_ERRORS:
        return _unavailable()
    return {"events": events, "next_before": rows[-1]["id"] if more and rows else None}


# ------------------------------------------- hooks used by the planning routes in main.py
# Best effort: a failure here is logged and never breaks the anonymous flow.

_PREF_FIELDS = ("careers", "credits", "include_summer", "priority")
_REC_FIELDS = ("code", "title", "credits", "score", "score_by_occupation", "similarity_by_occupation", "scoring_method")


def strip_audit_fields(result: dict) -> dict:
    """The recommendation as saved: no field that reveals the audit.

    Dropped: prerequisite "met" flags (which courses were taken), DegreeWorks
    requirement-block names, unmatched still-needed codes and candidate counts.
    """
    return {
        "catalog": result.get("catalog"),
        "model": result.get("model"),
        "scoring_method": result.get("scoring_method"),
        "occupations": result.get("occupations", []),
        "recommendations": [
            {
                **{field: row.get(field) for field in _REC_FIELDS if field in row},
                "requirement_blocks": [],
                "prerequisites": [{"code": p.get("code")} for p in row.get("prerequisites") or []],
            }
            for row in result.get("recommendations", [])
        ],
        "unmatched": [],
        # Per-career course order: only codes already in `recommendations`.
        "roles": [
            {"soc_code": role.get("soc_code"), "title": role.get("title"), "courses": list(role.get("courses") or [])}
            for role in result.get("roles") or []
        ],
        **({"combined": {"courses": list(result["combined"].get("courses") or [])}} if result.get("combined") else {}),
    }


def log_audit_upload(user: dict | None, request: Request) -> None:
    """Record that an audit was uploaded; nothing from the audit is stored."""
    if user is None:
        return
    try:
        with db.connect() as conn:
            log_event(conn, user, "audit_upload", {}, request)
    except Exception as exc:
        print(f"logging audit upload failed: {exc!r}", file=sys.stderr)


def persist_search(
    user: dict | None, request: Request, soc_codes: list[str], prefs: dict | None, recommendation: dict
) -> str | None:
    if user is None:
        return None
    search_id = uuid.uuid4()
    data = {
        "soc_codes": soc_codes,
        "prefs": {field: (prefs or {}).get(field) for field in _PREF_FIELDS if field in (prefs or {})},
        "recommendation": strip_audit_fields(recommendation),
    }
    try:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO searches (id, user_id, data_enc) VALUES (%s, %s, %s)",
                (search_id, user["id"], seal(user["key"], data, _search_aad(search_id))),
            )
            log_event(conn, user, "search", {"search_id": str(search_id), "soc_codes": soc_codes}, request)
            return str(search_id)
    except Exception as exc:
        print(f"saving search failed: {exc!r}", file=sys.stderr)
        return None


def log_question(user: dict | None, request: Request, endpoint: str, search_id: str | None, question: str) -> None:
    if user is None:
        return
    try:
        with db.connect() as conn:
            log_event(
                conn, user, "question", {"endpoint": endpoint, "search_id": search_id, "question": question[:500]}, request
            )
    except Exception as exc:
        print(f"logging question failed: {exc!r}", file=sys.stderr)
