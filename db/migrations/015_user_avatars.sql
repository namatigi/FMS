-- =====================================================================
-- 015: profile pictures on the account.
--
-- One small image per user (JPEG, PNG or WebP, at most 700 KB; the apps crop it square), kept in the
-- database so there is no separate file store to run. Shown in the mobile app and the web portal
-- for the signed-in user only. Removed with the user.
-- =====================================================================
SET search_path = fms, public;

CREATE TABLE IF NOT EXISTS user_avatars (
    user_id         UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    content_type    TEXT NOT NULL CHECK (content_type IN ('image/jpeg', 'image/png', 'image/webp')),
    content         BYTEA NOT NULL CHECK (octet_length(content) <= 716800),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
