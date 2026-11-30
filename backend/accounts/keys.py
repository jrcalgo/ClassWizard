"""Account encryption keys, generated once into their own Docker volume.

keys.json holds three random 32-byte keys:
  master_key  derives each user's data key (HKDF with the user's salt)
  hash_key    keys the HMAC used for lookups (email, Google ID, tokens)
  state_key   signs the Google sign-in state cookie
Losing the file makes every stored account unreadable, so back it up together
with the accounts database volume.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
from functools import lru_cache
from pathlib import Path

_NAMES = ("master_key", "hash_key", "state_key")


def key_dir() -> Path:
    return Path(os.environ.get("ACCOUNTS_KEY_DIR", "/var/lib/classwizard/keys"))


def _create(path: Path) -> None:
    """Write a fresh key file; a concurrent creator wins and we keep theirs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(
        {"version": 1, **{name: base64.b64encode(secrets.token_bytes(32)).decode() for name in _NAMES}}
    ).encode()
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())


@lru_cache(maxsize=1)
def load_keys() -> dict[str, bytes]:
    path = key_dir() / "keys.json"
    if not path.exists():
        _create(path)
    data = json.loads(path.read_text())
    keys = {name: base64.b64decode(data[name]) for name in _NAMES}
    if any(len(value) != 32 for value in keys.values()):
        raise RuntimeError(f"{path} is corrupt: every key must be 32 bytes")
    return keys


def available() -> bool:
    try:
        load_keys()
    except Exception:
        return False
    return True
