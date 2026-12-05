# Air quality forecast air-1

**Purpose:** Hourly PM2.5 for the next 48 hours per zone, with a likely range (10th-90th percentile).

**How it works:** One LightGBM model for all horizons (horizon is a feature), plus two quantile models for the range.

**Test results (data it never saw):**

```json
{
  "1-6h": {
    "mae": 4.3,
    "mae_persistence": 10.4,
    "mae_same_hour_yesterday": 6.3,
    "band_accuracy": 0.868
  },
  "7-24h": {
    "mae": 4.4,
    "mae_persistence": 11.2,
    "mae_same_hour_yesterday": 6.3,
    "band_accuracy": 0.866
  },
  "25-48h": {
    "mae": 4.4,
    "mae_persistence": 11.1,
    "mae_same_hour_yesterday": 6.3,
    "band_accuracy": 0.865
  },
  "range_coverage": 0.795
}
```

**Limits:** Cannot foresee burning events; Harmattan intensity varies by year.

_Trained on simulated data. Retrain on real readings before use._
