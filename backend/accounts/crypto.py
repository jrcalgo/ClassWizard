"""Field encryption and lookup hashes for the accounts database.

Every stored value is AES-256-GCM encrypted with a key derived for its user:
    user_key = HKDF-SHA256(master_key, salt=<user's random 16-byte salt>, info="cw-user-v1")
Each value gets a fresh 12-byte nonce, and the additional authenticated data
binds it to "<table>:<column>:<owner id>", so a ciphertext copied to another
column or another user's row fails to decrypt.

Values that must be found by equality (email, Google account id, session and
email tokens) are stored only as HMAC-SHA256 under a separate secret key.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from backend.accounts.keys import load_keys

_VERSION = b"\x01"
SALT_BYTES = 16


class DecryptionError(RuntimeError):
    pass


def new_salt() -> bytes:
    return os.urandom(SALT_BYTES)


def user_key(salt: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes(salt), info=b"cw-user-v1").derive(
        load_keys()["master_key"]
    )


def seal(key: bytes, value, aad: str) -> bytes:
    """Encrypt any JSON-serialisable value."""
    nonce = os.urandom(12)
    plaintext = json.dumps(value, separators=(",", ":")).encode("utf-8")
    return _VERSION + nonce + AESGCM(key).encrypt(nonce, plaintext, aad.encode("utf-8"))


def open_(key: bytes, blob: bytes | memoryview | None, aad: str):
    if blob is None:
        return None
    blob = bytes(blob)
    if blob[:1] != _VERSION or len(blob) < 1 + 12 + 16:
        raise DecryptionError("unknown ciphertext format")
    try:
        plaintext = AESGCM(key).decrypt(blob[1:13], blob[13:], aad.encode("utf-8"))
    except InvalidTag as exc:
        raise DecryptionError("ciphertext does not match its key or location") from exc
    return json.loads(plaintext)


def lookup_hash(kind: str, value: str) -> bytes:
    """Keyed, salted hash for equality lookups; the key never leaves the key volume."""
    return hmac.new(load_keys()["hash_key"], f"{kind}:{value}".encode("utf-8"), hashlib.sha256).digest()


def normal_email(email: str) -> str:
    return email.strip().lower()
