-- Account data now lives in the separate accounts-db service (backend/accounts/schema.sql).
-- Remove the old tables from the course database, including any saved audit ciphertext.
DROP TABLE IF EXISTS activity_log, chat_messages, searches, saved_audits, email_tokens, user_sessions, users CASCADE;
