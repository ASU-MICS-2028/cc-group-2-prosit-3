-- 004: account management: profile details, password changes and resets, sign-in lockout,
-- and a simulated email outbox (the prototype sends no real email; on AWS this would be Amazon SES).

ALTER TABLE users
  ADD COLUMN phone               text,
  ADD COLUMN job_title           text,
  ADD COLUMN language            text NOT NULL DEFAULT 'en' CHECK (language IN ('en', 'tw', 'ga')),
  -- Raised on every password change or reset: tokens issued before it stop working (signs out everywhere).
  ADD COLUMN token_version       integer NOT NULL DEFAULT 0,
  ADD COLUMN failed_logins       integer NOT NULL DEFAULT 0,
  ADD COLUMN locked_until        timestamptz,
  ADD COLUMN password_changed_at timestamptz,
  ADD COLUMN created_at          timestamptz NOT NULL DEFAULT now();

-- One-time links for "forgot password", admin resets and invitations. Only a SHA-256 hash of the
-- token is stored, so a copy of this table cannot be used to reset anyone's password.
CREATE TABLE password_tokens (
  token_hash  text PRIMARY KEY,
  user_id     text NOT NULL REFERENCES users ON DELETE CASCADE,
  purpose     text NOT NULL CHECK (purpose IN ('reset', 'invite')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  expires_at  timestamptz NOT NULL,
  used_at     timestamptz
);
CREATE INDEX password_tokens_user ON password_tokens (user_id, created_at DESC);

-- Simulated email: what would have been sent. Only admins can read it (Admin > Email outbox).
CREATE TABLE email_outbox (
  id          bigserial PRIMARY KEY,
  to_email    text NOT NULL,
  subject     text NOT NULL,
  body        text NOT NULL,
  link        text,
  created_at  timestamptz NOT NULL DEFAULT now()
);
