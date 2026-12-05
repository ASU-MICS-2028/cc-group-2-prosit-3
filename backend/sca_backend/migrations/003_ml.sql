-- 003: model registry, weather forecasts, report classification confidence.

CREATE TABLE models (
  name        text NOT NULL,                 -- flood, bins, air, anomaly, reports
  version     text NOT NULL,                 -- flood-2
  role        text NOT NULL CHECK (role IN ('production', 'shadow', 'retired')),
  metrics     jsonb NOT NULL,                -- test results on data the model never saw
  trained_at  timestamptz NOT NULL,
  PRIMARY KEY (name, version)
);

-- Rainfall forecasts per zone (from the Met agency in reality; simulated here).
CREATE TABLE weather_forecasts (
  zone_id     text NOT NULL REFERENCES zones,
  issued_at   timestamptz NOT NULL,
  rain_2h_mm  real NOT NULL,
  rain_6h_mm  real NOT NULL,
  source      text NOT NULL,
  PRIMARY KEY (zone_id, issued_at)
);

ALTER TABLE reports ADD COLUMN category_confidence real;

CREATE UNIQUE INDEX anomalies_once ON anomalies (sensor_id, kind, detected_at);
