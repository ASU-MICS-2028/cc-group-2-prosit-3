-- 001: zones, gateways, sensors, readings, and pipeline bookkeeping.
--
-- Plain PostgreSQL 16, no extensions, so the same schema runs on a laptop,
-- in Docker, and on Amazon RDS (which does not offer TimescaleDB).
-- Database columns use snake_case; the API turns them into camelCase JSON.

CREATE TABLE zones (
  zone_id      text PRIMARY KEY,
  code         text NOT NULL UNIQUE,              -- EL, MK
  name         text NOT NULL,
  kind         text NOT NULL,
  outline      jsonb NOT NULL,                    -- [[lat, lng], ...]
  depot        jsonb NOT NULL,                    -- [lat, lng] where collection trucks start
  subscribers  integer NOT NULL DEFAULT 0,        -- SMS subscribers (a count, never numbers)
  collectors   integer NOT NULL DEFAULT 0
);

CREATE TABLE gateways (
  gateway_id    text PRIMARY KEY,
  zone_id       text NOT NULL REFERENCES zones,
  lat           double precision,
  lng           double precision,
  online        boolean NOT NULL DEFAULT false,
  storm_mode    boolean NOT NULL DEFAULT false,
  backlog       integer NOT NULL DEFAULT 0,
  last_seen_at  timestamptz,
  last_status   jsonb
);

CREATE TABLE sensors (
  sensor_id       text PRIMARY KEY,
  type            text NOT NULL CHECK (type IN ('drain', 'bin', 'air', 'rain')),
  zone_id         text NOT NULL REFERENCES zones,
  gateway_id      text REFERENCES gateways,
  place           text NOT NULL,
  lat             double precision NOT NULL,
  lng             double precision NOT NULL,
  installed_at    timestamptz,
  in_maintenance  boolean NOT NULL DEFAULT false,
  -- health, kept up to date by the ingest service
  battery         smallint,
  rssi            smallint,
  last_seen_at    timestamptz,
  last_seq        bigint
);
CREATE INDEX sensors_zone_type ON sensors (zone_id, type);

-- One row per measurement. The primary key (sensor, time) makes duplicate
-- deliveries harmless: MQTT QoS 1 is "at least once", and a second copy of a
-- reading is simply ignored (INSERT ... ON CONFLICT DO NOTHING).
CREATE TABLE readings (
  sensor_id    text NOT NULL REFERENCES sensors,
  ts           timestamptz NOT NULL,               -- when the sensor measured
  value        double precision,                   -- null = no value
  battery      smallint,
  seq          bigint,
  buffered     boolean NOT NULL DEFAULT false,
  simulated    boolean NOT NULL DEFAULT true,
  received_at  timestamptz NOT NULL DEFAULT now(), -- when the cloud got it
  PRIMARY KEY (sensor_id, ts)
);
-- BRIN: a tiny index that suits data arriving roughly in time order (zone-wide time ranges).
CREATE INDEX readings_ts_brin ON readings USING brin (ts);

-- The newest reading per sensor, kept by the ingest service so the dashboard
-- never has to scan history to draw the map.
CREATE TABLE latest_readings (
  sensor_id    text PRIMARY KEY REFERENCES sensors,
  ts           timestamptz NOT NULL,
  value        double precision,
  received_at  timestamptz NOT NULL
);

-- Messages that failed validation: kept for debugging instead of silently lost
-- (a "dead-letter queue").
CREATE TABLE rejected_messages (
  id           bigserial PRIMARY KEY,
  received_at  timestamptz NOT NULL DEFAULT now(),
  topic        text NOT NULL,
  reason       text NOT NULL,
  payload      text NOT NULL
);

-- Throughput per minute of wall-clock time: the evidence for "thousands of readings per minute".
CREATE TABLE ingest_metrics (
  minute        timestamptz PRIMARY KEY,
  received      integer NOT NULL DEFAULT 0,
  inserted      integer NOT NULL DEFAULT 0,
  duplicates    integer NOT NULL DEFAULT 0,
  rejected      integer NOT NULL DEFAULT 0,
  batches       integer NOT NULL DEFAULT 0,
  max_lag_ms    integer NOT NULL DEFAULT 0          -- broker -> database, worst case
);

-- The simulator's clock (demo only). When the platform runs in simulated
-- time, "now" everywhere in the backend means this value.
CREATE TABLE sim_clock (
  id          smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  ts          timestamptz NOT NULL,
  speed       real NOT NULL,
  scenario    text,
  updated_at  timestamptz NOT NULL DEFAULT now()
);
