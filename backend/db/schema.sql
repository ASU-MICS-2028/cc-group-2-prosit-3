-- SmartCity Accra database schema (data contract §4, draft).
-- PostgreSQL 15+. Uses TimescaleDB when it is installed; plain Postgres works too
-- (used by the local tests), just without automatic time partitioning.
-- Column names are snake_case (contract §1). All times are timestamptz in UTC.

-- ---------------------------------------------------------------- places ----

CREATE TABLE zones (
  zone_id         text PRIMARY KEY,                 -- east-legon | makola
  code            text NOT NULL UNIQUE,             -- EL | MK (used inside IDs)
  name            text NOT NULL,
  kind            text NOT NULL,                    -- "Residential", "Market / commerce"
  outline         jsonb NOT NULL,                   -- [[lat, lng], ...]
  -- Residents and traders subscribed to SMS alerts. A count only: phone
  -- numbers live with the SMS provider, never in this database or the API.
  subscriber_count  integer NOT NULL DEFAULT 0 CHECK (subscriber_count >= 0)
);

CREATE TABLE gateways (
  gateway_id    text PRIMARY KEY CHECK (gateway_id ~ '^GW-[A-Z]{2}-[0-9]{2}$'),
  zone_id       text NOT NULL REFERENCES zones,
  last_seen_at  timestamptz,
  state         text NOT NULL DEFAULT 'unknown' CHECK (state IN ('online', 'buffering', 'offline', 'unknown'))
);

-- One row per sensor (the registry). Rain gauges are sensors with type 'rain'.
CREATE TABLE sensors (
  sensor_id       text PRIMARY KEY CHECK (sensor_id ~ '^(DL|BF|AQ|RG)-[A-Z]{2}-[0-9]{2}$'),
  type            text NOT NULL CHECK (type IN ('drain', 'bin', 'air', 'rain')),
  zone_id         text NOT NULL REFERENCES zones,
  place           text NOT NULL,
  lat             double precision NOT NULL,
  lng             double precision NOT NULL,
  installed_at    timestamptz,
  in_maintenance  boolean NOT NULL DEFAULT false
);
CREATE INDEX sensors_zone_type ON sensors (zone_id, type);

-- ------------------------------------------------------------- readings ----

CREATE TABLE readings (
  sensor_id    text NOT NULL REFERENCES sensors,
  ts           timestamptz NOT NULL,              -- when the sensor measured
  value        double precision,                  -- null = no value
  battery      smallint CHECK (battery BETWEEN 0 AND 100),
  seq          bigint,
  buffered     boolean NOT NULL DEFAULT false,
  simulated    boolean NOT NULL DEFAULT true,
  received_at  timestamptz NOT NULL DEFAULT now(), -- when the cloud got it
  PRIMARY KEY (sensor_id, ts)                      -- also blocks duplicates
);

-- Latest known state per sensor, kept up to date by ingest. Makes "latest
-- reading" and health checks one cheap lookup instead of a scan of readings.
CREATE TABLE sensor_state (
  sensor_id        text PRIMARY KEY REFERENCES sensors,
  last_ts          timestamptz,                   -- newest measurement time
  last_value       double precision,
  battery          smallint,
  last_seq         bigint,
  last_seen_at     timestamptz,                   -- newest received_at
  missing_count    bigint NOT NULL DEFAULT 0,     -- messages lost (gaps in seq)
  duplicate_count  bigint NOT NULL DEFAULT 0,    -- repeats dropped
  flags            jsonb NOT NULL DEFAULT '[]'    -- fault checks, set by the scheduled job
);

-- ----------------------------------------------------------- ML outputs ----

CREATE TABLE flood_risk (                         -- contract §5.1
  zone_id        text NOT NULL REFERENCES zones,
  at             timestamptz NOT NULL,
  score          double precision NOT NULL CHECK (score BETWEEN 0 AND 100),
  horizon_hours  integer NOT NULL,
  confidence     double precision CHECK (confidence BETWEEN 0 AND 1),
  top_factors    text[] NOT NULL DEFAULT '{}',
  model_version  text NOT NULL,
  PRIMARY KEY (zone_id, at)
);

CREATE TABLE bin_forecasts (                      -- contract §5.2
  sensor_id          text NOT NULL REFERENCES sensors,
  at                 timestamptz NOT NULL,
  predicted_full_at  timestamptz,
  model_version      text NOT NULL,
  PRIMARY KEY (sensor_id, at)
);

CREATE TABLE air_forecasts (                      -- contract §5.3
  zone_id        text NOT NULL REFERENCES zones,
  issued_at      timestamptz NOT NULL,
  hourly         jsonb NOT NULL,                  -- [{ts, pm25, low, high}, ...]
  model_version  text NOT NULL,
  PRIMARY KEY (zone_id, issued_at)
);

-- ------------------------------------------------------------- people ----

-- Staff only. Citizens never get an account.
CREATE TABLE users (
  user_id       text PRIMARY KEY,                 -- U-01
  cognito_sub   text UNIQUE,                      -- set once they first log in
  name          text NOT NULL,                    -- fake names in demo data
  email         text NOT NULL UNIQUE,
  role          text NOT NULL CHECK (role IN ('ama', 'nadmo', 'collector', 'admin')),
  zone_id       text REFERENCES zones,            -- null = all zones
  status        text NOT NULL DEFAULT 'invited' CHECK (status IN ('invited', 'active', 'suspended')),
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------ approval workflow ----

CREATE TABLE suggestions (                        -- contract §6.4, design brief §8
  id                 text PRIMARY KEY,            -- sug_...
  kind               text NOT NULL CHECK (kind IN ('flood', 'waste', 'air')),
  zone_id            text NOT NULL REFERENCES zones,
  title              text NOT NULL,
  severity           text NOT NULL CHECK (severity IN ('watch', 'danger')),
  trigger            jsonb NOT NULL,              -- {sensorId, value, limit, unit}
  evidence           text NOT NULL,
  confidence         double precision CHECK (confidence BETWEEN 0 AND 1),
  top_factors        text[] NOT NULL DEFAULT '{}',
  source             text NOT NULL,               -- model version or rule name
  created_at         timestamptz NOT NULL,
  expires_at         timestamptz NOT NULL,
  draft              jsonb NOT NULL,              -- {en, tw, ga} as generated
  state              text NOT NULL DEFAULT 'suggested'
                     CHECK (state IN ('suggested', 'in-review', 'edited', 'waiting-second', 'sent', 'rejected', 'expired')),
  locked_by          text REFERENCES users,       -- officer reviewing it now
  locked_at          timestamptz,
  messages           jsonb,                       -- {en, tw, ga} after editing
  review_severity    text CHECK (review_severity IN ('watch', 'danger')),
  scope              text CHECK (scope IN ('zone', 'all')),
  channels           jsonb,                       -- {sms, app}
  copy_nadmo         boolean,
  first_approved_by  text REFERENCES users,       -- for the two-officer check
  reject_reason      text,
  reject_note        text,
  escalated          boolean NOT NULL DEFAULT false,
  updated_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX suggestions_state ON suggestions (state, created_at DESC);
-- At most one open suggestion per zone and kind: new evidence updates it instead.
CREATE UNIQUE INDEX suggestions_one_pending ON suggestions (zone_id, kind)
  WHERE state IN ('suggested', 'in-review', 'edited', 'waiting-second', 'expired');

CREATE TABLE alerts (                             -- what was actually sent
  id             text PRIMARY KEY,                -- alt_...
  suggestion_id  text UNIQUE REFERENCES suggestions,
  kind           text NOT NULL CHECK (kind IN ('flood', 'waste', 'air')),
  zone_id        text NOT NULL REFERENCES zones,  -- zone it was raised for
  scope          text NOT NULL CHECK (scope IN ('zone', 'all')),
  severity       text NOT NULL CHECK (severity IN ('watch', 'danger')),
  title          text NOT NULL,
  messages       jsonb NOT NULL,
  channels       jsonb NOT NULL,
  is_public      boolean NOT NULL,
  copy_nadmo     boolean NOT NULL,
  sent_at        timestamptz NOT NULL,
  sent_by        text NOT NULL REFERENCES users,
  delivery       jsonb NOT NULL DEFAULT '{"total": 0, "delivered": 0, "failed": 0}',
  -- SMS dispatch: 'none' (SMS not chosen), 'pending' (waiting to send),
  -- 'sending' (claimed by a sender at sms_claimed_at), 'done'.
  sms_state      text NOT NULL DEFAULT 'none' CHECK (sms_state IN ('none', 'pending', 'sending', 'done')),
  sms_claimed_at timestamptz
);
CREATE INDEX alerts_zone_sent ON alerts (zone_id, sent_at DESC);
CREATE INDEX alerts_sms_waiting ON alerts (sent_at) WHERE sms_state IN ('pending', 'sending');

CREATE TABLE alert_acks (                         -- NADMO "seen it"
  alert_id  text NOT NULL REFERENCES alerts,
  user_id   text NOT NULL REFERENCES users,
  at        timestamptz NOT NULL,
  PRIMARY KEY (alert_id, user_id)
);

-- Citizens say whether an alert was useful: their voice in how the AI is tuned
-- (brief, week 4). One answer per phone per alert; only a device hash is kept.
CREATE TABLE alert_feedback (
  alert_id     text NOT NULL REFERENCES alerts,
  device_hash  text NOT NULL,
  useful       boolean NOT NULL,
  comment      text NOT NULL DEFAULT '',
  at           timestamptz NOT NULL,
  PRIMARY KEY (alert_id, device_hash)
);

-- Every workflow and admin action. Rows can be added but never changed or
-- removed (design brief §8.3, accountability under Act 843).
CREATE TABLE audit (
  id       bigserial PRIMARY KEY,
  at       timestamptz NOT NULL DEFAULT now(),
  subject  text NOT NULL,                         -- sug_..., U-03, BF-EL-04, R-1042
  who      text NOT NULL,                         -- user id, or 'system'
  role     text NOT NULL,
  action   text NOT NULL,
  detail   jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_subject ON audit (subject, at);

CREATE FUNCTION audit_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit entries cannot be changed or deleted';
END $$;
CREATE TRIGGER audit_no_update BEFORE UPDATE OR DELETE ON audit
  FOR EACH ROW EXECUTE FUNCTION audit_is_append_only();
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit
  FOR EACH STATEMENT EXECUTE FUNCTION audit_is_append_only();

-- ------------------------------------------------------------ field work ----

CREATE TABLE bin_collections (                    -- POST /bins/{id}/emptied
  sensor_id     text NOT NULL REFERENCES sensors,
  emptied_at    timestamptz NOT NULL,
  collector_id  text NOT NULL REFERENCES users,
  PRIMARY KEY (sensor_id, emptied_at)
);

CREATE SEQUENCE report_ref START 1001;

-- Citizen reports. Only a hash of the random device ID is stored, so even the
-- database cannot link a report back to the phone's raw ID.
CREATE TABLE reports (
  ref          text PRIMARY KEY DEFAULT 'R-' || nextval('report_ref'),
  device_hash  text NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('drain', 'bin', 'burning')),
  zone_id      text NOT NULL REFERENCES zones,
  place        text NOT NULL,
  note         text NOT NULL DEFAULT '',
  photo        text,                              -- object key, null if none
  category     text,                              -- from the note: sca_core/triage.py, later Clifford's model
  urgent       boolean NOT NULL DEFAULT false,    -- e.g. "water in houses": shown first to AMA
  status       text NOT NULL DEFAULT 'received' CHECK (status IN ('received', 'assigned', 'fixed')),
  assigned_to  text,                              -- team, e.g. "Drain crew"
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX reports_device ON reports (device_hash, created_at DESC);
CREATE INDEX reports_zone_status ON reports (zone_id, status);

-- --------------------------------------------------------- TimescaleDB ----

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb') THEN
    CREATE EXTENSION IF NOT EXISTS timescaledb;
    PERFORM create_hypertable('readings', 'ts', chunk_time_interval => interval '1 day');
  END IF;
END $$;
