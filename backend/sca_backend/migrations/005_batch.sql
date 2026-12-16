-- 005: results of the MapReduce batch layer (mapreduce/, `sca-mr pipeline` then `sca-mr load-db`).
-- One row per zone per day, computed from the whole readings archive. Served read-only by
-- GET /api/v1/open/daily for the open data portal. Zone-level only: no device or personal data.

CREATE TABLE IF NOT EXISTS zone_daily_stats (
  zone_id            text NOT NULL,
  day                date NOT NULL,
  stats              jsonb NOT NULL,          -- every figure the job produced
  pm25_mean          real,                    -- SDG 11.6.2 stand-in (time-weighted daily mean, ug/m3)
  bin_full_share     real,                    -- SDG 11.6.1 stand-in (share of bin-time over 90% full)
  flood_drain_hours  real,                    -- drain-hours at flood level (>= 80%)
  rain_mm            real,
  uptime             real,                    -- share of sensor-time with a fresh reading (target 0.995)
  computed_at        timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (zone_id, day)
);
