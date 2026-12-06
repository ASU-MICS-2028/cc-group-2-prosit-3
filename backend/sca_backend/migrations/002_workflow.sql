-- 002: people, AI suggestions and the approval workflow, alerts, citizen reports,
-- collector tasks, the audit log, and the tables the ML worker fills.

CREATE TABLE users (
  user_id        text PRIMARY KEY,                    -- U-01
  name           text NOT NULL,
  email          text NOT NULL UNIQUE,
  role           text NOT NULL CHECK (role IN ('ama', 'nadmo', 'collector', 'admin')),
  zone_id        text REFERENCES zones,               -- NULL = all zones
  status         text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'invited')),
  mfa            boolean NOT NULL DEFAULT false,
  password_hash  text,                                -- local demo logins only; AWS uses Cognito
  last_active_at timestamptz,
  CHECK (role <> 'collector' OR zone_id IS NOT NULL)  -- field workers belong to one zone
);

-- An AI suggestion and everything that happens to it on the review screen.
CREATE TABLE suggestions (
  id             text PRIMARY KEY,                    -- sug_...
  kind           text NOT NULL CHECK (kind IN ('flood', 'waste', 'air')),
  zone_id        text NOT NULL REFERENCES zones,
  title          text NOT NULL,
  severity       text NOT NULL CHECK (severity IN ('watch', 'danger')),
  trigger        jsonb NOT NULL,                      -- {sensorId, value, limit, unit}
  evidence       text NOT NULL,
  confidence     real,
  top_factors    jsonb NOT NULL DEFAULT '[]',
  source         text NOT NULL,                       -- model or rule, e.g. flood-0.1
  created_at     timestamptz NOT NULL,
  expires_at     timestamptz,
  draft          jsonb NOT NULL,                      -- {en, tw, ga}
  audience       jsonb NOT NULL,                      -- {label, count, isPublic}: counts only
  plan           jsonb,                               -- e.g. a collection route for waste suggestions
  state          text NOT NULL DEFAULT 'suggested'
                 CHECK (state IN ('suggested', 'in-review', 'edited', 'waiting-second', 'sent', 'rejected', 'expired')),
  locked_by      text REFERENCES users,
  locked_at      timestamptz,
  first_approver text REFERENCES users,
  decision       jsonb,                               -- final messages, scope, channels, reject reason
  decided_at     timestamptz,
  dedupe_key     text NOT NULL                        -- kind:zone, so one open suggestion per problem
);
CREATE UNIQUE INDEX suggestions_one_open ON suggestions (dedupe_key)
  WHERE state IN ('suggested', 'in-review', 'edited', 'waiting-second');
CREATE INDEX suggestions_state ON suggestions (state, created_at DESC);

CREATE TABLE alerts (
  id              text PRIMARY KEY,                   -- alt_...
  suggestion_id   text REFERENCES suggestions,
  kind            text NOT NULL,
  severity        text NOT NULL,
  zone_ids        text[] NOT NULL,
  is_public       boolean NOT NULL,
  messages        jsonb NOT NULL,
  channels        jsonb NOT NULL,
  copy_nadmo      boolean NOT NULL DEFAULT false,
  escalated       boolean NOT NULL DEFAULT false,     -- nobody decided in time: sent to NADMO, not the public
  sent_at         timestamptz NOT NULL,
  approved_by     text[] NOT NULL DEFAULT '{}',
  recipients      integer NOT NULL DEFAULT 0,
  delivered       integer NOT NULL DEFAULT 0,
  failed          integer NOT NULL DEFAULT 0,
  acknowledged_at timestamptz,
  acknowledged_by text REFERENCES users
);
CREATE INDEX alerts_sent ON alerts (sent_at DESC);

-- Work for collectors, created when an officer approves a waste suggestion.
CREATE TABLE tasks (
  id            text PRIMARY KEY,                     -- tsk_...
  zone_id       text NOT NULL REFERENCES zones,
  suggestion_id text REFERENCES suggestions,
  sensor_ids    text[] NOT NULL,                      -- bins to empty, in route order
  message       text NOT NULL,
  due_at        timestamptz,
  status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done')),
  created_at    timestamptz NOT NULL,
  done_at       timestamptz
);

CREATE TABLE collections (
  id         bigserial PRIMARY KEY,
  sensor_id  text NOT NULL REFERENCES sensors,
  at         timestamptz NOT NULL,
  user_id    text REFERENCES users,
  task_id    text REFERENCES tasks
);
CREATE INDEX collections_sensor ON collections (sensor_id, at DESC);

-- Citizen reports. No names, no phone numbers. The device ID is stored only as
-- a salted hash, so even a database leak does not link reports to a phone.
CREATE TABLE reports (
  ref          text PRIMARY KEY,                      -- R-1042
  device_hash  text NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('drain', 'bin', 'burning')),
  zone_id      text NOT NULL REFERENCES zones,
  place        text NOT NULL,
  note         text NOT NULL DEFAULT '',
  category     text,                                  -- filled by the NLP model (Stage 4)
  urgency      text,
  status       text NOT NULL DEFAULT 'received' CHECK (status IN ('received', 'assigned', 'fixed')),
  created_at   timestamptz NOT NULL,
  updated_at   timestamptz NOT NULL
);
CREATE SEQUENCE report_ref_seq START 1001;
CREATE INDEX reports_device ON reports (device_hash, created_at DESC);

-- Who did what, when. Append-only: the database itself refuses edits and deletes.
CREATE TABLE audit_log (
  id       bigserial PRIMARY KEY,
  at       timestamptz NOT NULL,
  subject  text NOT NULL,                             -- suggestion, alert, user or sensor id
  who      text NOT NULL,                             -- user id, or 'system'
  role     text NOT NULL,
  action   text NOT NULL,
  detail   jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_subject ON audit_log (subject, id);

CREATE FUNCTION audit_log_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_log is append-only';
END $$;
CREATE TRIGGER audit_log_no_update BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_is_append_only();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION audit_log_is_append_only();

-- ---------------------------------------------------------------- ML outputs (Stage 4 fills these)
CREATE TABLE flood_risk (
  zone_id        text NOT NULL REFERENCES zones,
  at             timestamptz NOT NULL,
  score          real NOT NULL,                       -- 0-100
  horizon_hours  real NOT NULL,
  confidence     real NOT NULL,
  top_factors    jsonb NOT NULL,
  model_version  text NOT NULL,
  PRIMARY KEY (zone_id, at, model_version)
);

CREATE TABLE bin_forecasts (
  sensor_id          text NOT NULL REFERENCES sensors,
  at                 timestamptz NOT NULL,
  predicted_full_at  timestamptz,
  model_version      text NOT NULL,
  PRIMARY KEY (sensor_id, at, model_version)
);

CREATE TABLE air_forecasts (
  zone_id        text NOT NULL REFERENCES zones,
  issued_at      timestamptz NOT NULL,
  hourly         jsonb NOT NULL,                      -- [{ts, pm25, low, high}]
  model_version  text NOT NULL,
  PRIMARY KEY (zone_id, issued_at, model_version)
);

CREATE TABLE anomalies (
  id             bigserial PRIMARY KEY,
  sensor_id      text NOT NULL REFERENCES sensors,
  detected_at    timestamptz NOT NULL,
  kind           text NOT NULL,                       -- stuck | spike | drift | disagrees
  detail         text NOT NULL,
  score          real,
  model_version  text NOT NULL,
  resolved_at    timestamptz
);
CREATE INDEX anomalies_open ON anomalies (sensor_id) WHERE resolved_at IS NULL;
