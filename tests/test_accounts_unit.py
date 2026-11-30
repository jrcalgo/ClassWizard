"""Account building blocks that need no database: hashing, encryption, CSRF, OAuth state."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("cryptography")
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.accounts import crypto, google, passwords
from backend.accounts.csrf import OriginCheckMiddleware


def test_password_hash_round_trip_and_rejects_wrong_password():
    stored = passwords.hash_password("correct horse battery")
    assert stored.startswith("scrypt$")
    assert passwords.verify_password("correct horse battery", stored)
    assert not passwords.verify_password("correct horse batterY", stored)
    assert not passwords.verify_password("anything", None)
    assert not passwords.verify_password("anything", "garbage")
    assert not passwords.needs_rehash(stored)
    assert passwords.needs_rehash("scrypt$14$8$1$abc$def")


def test_same_password_gets_different_salts():
    assert passwords.hash_password("same password") != passwords.hash_password("same password")


def test_password_rules():
    assert passwords.password_problem("short") is not None
    assert passwords.password_problem(" " * 10) is not None
    assert passwords.password_problem("x" * 300) is not None
    assert passwords.password_problem("long enough") is None


@pytest.fixture(autouse=True)
def key_dir(tmp_path, monkeypatch):
    """Every test gets its own freshly generated key file."""
    from backend.accounts import keys

    monkeypatch.setenv("ACCOUNTS_KEY_DIR", str(tmp_path / "keys"))
    keys.load_keys.cache_clear()
    yield tmp_path / "keys"
    keys.load_keys.cache_clear()


def test_key_file_created_once_and_private(key_dir):
    from backend.accounts import keys

    first = keys.load_keys()
    path = key_dir / "keys.json"
    assert (path.stat().st_mode & 0o777) == 0o600
    keys.load_keys.cache_clear()
    assert keys.load_keys() == first  # reused, not regenerated
    assert set(first) == {"master_key", "hash_key", "state_key"}
    assert all(len(v) == 32 for v in first.values())


def test_seal_round_trip_and_binding():
    salt_a, salt_b = crypto.new_salt(), crypto.new_salt()
    key_a, key_b = crypto.user_key(salt_a), crypto.user_key(salt_b)
    assert key_a != key_b
    blob = crypto.seal(key_a, {"email": "student@example.edu"}, "users:email:1")
    assert b"student@example.edu" not in blob
    assert crypto.open_(key_a, blob, "users:email:1") == {"email": "student@example.edu"}
    # Same value twice gives different ciphertext (fresh nonce).
    assert blob != crypto.seal(key_a, {"email": "student@example.edu"}, "users:email:1")
    with pytest.raises(crypto.DecryptionError):
        crypto.open_(key_b, blob, "users:email:1")  # another user's key
    with pytest.raises(crypto.DecryptionError):
        crypto.open_(key_a, blob, "users:email:2")  # moved to another row
    with pytest.raises(crypto.DecryptionError):
        crypto.open_(key_a, blob, "users:display_name:1")  # moved to another column


def test_lookup_hash_is_stable_and_keyed(key_dir):
    from backend.accounts import keys

    a = crypto.lookup_hash("email", "a@b.co")
    assert a == crypto.lookup_hash("email", "a@b.co")
    assert a != crypto.lookup_hash("google-sub", "a@b.co")
    assert len(a) == 32
    # A different secret key gives a different hash.
    (key_dir / "keys.json").unlink()
    keys.load_keys.cache_clear()
    assert crypto.lookup_hash("email", "a@b.co") != a


def test_strip_audit_fields_removes_everything_audit_derived():
    from backend.accounts.routes import strip_audit_fields

    result = {
        "catalog": "Undergraduate 2026-2027",
        "scoring_method": "spark_blended",
        "occupations": [{"soc_code": "15-1252.00", "title": "Software Developers"}],
        "candidate_count": 7,
        "unmatched": [{"code": "ITSC 4990", "requirement_blocks": ["Major Elective"]}],
        "recommendations": [
            {
                "code": "ITSC 3155",
                "title": "Software Engineering",
                "credits": 3,
                "score": 4.2,
                "score_by_occupation": {"15-1252.00": 4.2},
                "requirement_blocks": ["Software Engineering"],
                "prerequisites": [{"code": "ITSC 2214", "met": True}],
            }
        ],
        "roles": [{"soc_code": "15-1252.00", "title": "Software Developers", "courses": ["ITSC 3155"]}],
        "combined": {"courses": ["ITSC 3155"]},
    }
    saved = strip_audit_fields(result)
    assert saved["roles"] == result["roles"]  # per-career order of codes already saved
    assert saved["combined"] == {"courses": ["ITSC 3155"]}
    text = repr(saved)
    assert "met" not in text.replace("method", "")
    assert "ITSC 4990" not in text and "Major Elective" not in text and "candidate_count" not in text
    rec = saved["recommendations"][0]
    assert rec["requirement_blocks"] == [] and rec["prerequisites"] == [{"code": "ITSC 2214"}]
    assert rec["score"] == 4.2 and rec["title"] == "Software Engineering"


def _csrf_client(monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:8501")
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    app = FastAPI()
    app.add_middleware(OriginCheckMiddleware)

    @app.post("/thing")
    def thing():
        return {"ok": True}

    @app.get("/thing")
    def read():
        return {"ok": True}

    return TestClient(app)


def test_csrf_allows_same_origin_and_headerless(monkeypatch):
    client = _csrf_client(monkeypatch)
    assert client.post("/thing", headers={"Origin": "http://localhost:8501"}).status_code == 200
    assert client.post("/thing").status_code == 200
    assert client.post("/thing", headers={"Referer": "http://localhost:8501/login"}).status_code == 200


def test_csrf_rejects_foreign_origin(monkeypatch):
    client = _csrf_client(monkeypatch)
    assert client.post("/thing", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/thing", headers={"Origin": "null"}).status_code == 403
    assert client.post("/thing", headers={"Referer": "https://evil.example/x"}).status_code == 403
    # Same-origin requests pass even when the host differs from PUBLIC_BASE_URL
    # (e.g. the app opened at 127.0.0.1 instead of localhost).
    assert client.post("/thing", headers={"Origin": "http://testserver"}).status_code == 200
    assert client.post("/thing", headers={"Origin": "http://127.0.0.1:8501", "Host": "127.0.0.1:8501"}).status_code == 200
    assert client.post("/thing", headers={"Origin": "https://evil.example", "Host": "127.0.0.1:8501"}).status_code == 403
    # Safe methods are never blocked.
    assert client.get("/thing", headers={"Origin": "https://evil.example"}).status_code == 200


def test_google_state_is_signed():
    state, cookie = google.new_state()
    assert google.state_matches(state, cookie)
    assert not google.state_matches("other", cookie)
    assert not google.state_matches(state, cookie[:-1] + ("0" if cookie[-1] != "0" else "1"))
    assert not google.state_matches(state, None)
