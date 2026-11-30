-- Accounts database (the separate accounts-db service). Applied on every boot by
-- `python -m backend.accounts.migrate`; idempotent.
--
-- Nothing here is readable without the keys in the accounts-keys volume:
--   *_enc   AES-256-GCM ciphertext under the owning user's derived key
--   *_hash  HMAC-SHA256 under a separate secret key (equality lookups only)
-- Only ids, foreign keys and timestamps (needed for expiry and ordering) are
-- plaintext. DegreeWorks audits are never stored.

CREATE TABLE IF NOT EXISTS users (
    id                 uuid PRIMARY KEY,
    key_salt           bytea NOT NULL,
    email_hash         bytea NOT NULL UNIQUE,
    email_enc          bytea NOT NULL,
    password_hash      text,                -- scrypt with a per-password salt; NULL for Google-only
    google_sub_hash    bytea UNIQUE,
    display_name_enc   bytea,
    email_verified_at  timestamptz,
    created_at         timestamptz NOT NULL DEFAULT now(),
    last_login_at      timestamptz
);

CREATE TABLE IF NOT EXISTS user_sessions (
    id            bigserial PRIMARY KEY,
    user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash    bytea NOT NULL UNIQUE,
    client_enc    bytea,
    created_at    timestamptz NOT NULL DEFAULT now(),
    expires_at    timestamptz NOT NULL,
    last_seen_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS user_sessions_user_idx ON user_sessions (user_id);

CREATE TABLE IF NOT EXISTS email_tokens (
    token_hash    bytea PRIMARY KEY,         -- HMAC of purpose + token
    purpose_hash  bytea NOT NULL,            -- HMAC of user + purpose, to retire older tokens
    user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at    timestamptz NOT NULL DEFAULT now(),
    expires_at    timestamptz NOT NULL,
    used_at       timestamptz
);
CREATE INDEX IF NOT EXISTS email_tokens_purpose_idx ON email_tokens (purpose_hash);

CREATE TABLE IF NOT EXISTS searches (
    id          uuid PRIMARY KEY,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    data_enc    bytea NOT NULL,              -- careers, preferences, recommended courses
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS searches_user_idx ON searches (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id          bigserial PRIMARY KEY,
    search_id   uuid NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
    data_enc    bytea NOT NULL,              -- role, content, sources
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_messages_search_idx ON chat_messages (search_id, id);

CREATE TABLE IF NOT EXISTS activity_log (
    id          bigserial PRIMARY KEY,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    data_enc    bytea NOT NULL,              -- event, detail, ip, user agent
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS activity_log_user_idx ON activity_log (user_id, id DESC);
