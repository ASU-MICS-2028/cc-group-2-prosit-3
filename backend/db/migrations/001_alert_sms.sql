-- For a database made from schema.sql before SMS sending was added (stage 10).
-- New databases get this from schema.sql already. Safe to run twice.
--   psql "$DATABASE_URL" -f db/migrations/001_alert_sms.sql
ALTER TABLE alerts
  ADD COLUMN IF NOT EXISTS sms_state text NOT NULL DEFAULT 'none'
    CHECK (sms_state IN ('none', 'pending', 'sending', 'done')),
  ADD COLUMN IF NOT EXISTS sms_claimed_at timestamptz;
CREATE INDEX IF NOT EXISTS alerts_sms_waiting ON alerts (sent_at) WHERE sms_state IN ('pending', 'sending');
