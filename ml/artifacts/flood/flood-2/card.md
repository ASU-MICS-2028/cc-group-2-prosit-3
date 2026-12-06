# Flood risk model flood-2

**Purpose:** Probability that any drain in a zone reaches 80% (act now) within the next 2 hours. Shown as a 0-100 score.

**How it works:** LightGBM gradient-boosted trees on 15-minute zone features (the same plus overflowing-bin (litter) features), calibrated with isotonic regression. Each prediction comes with its top reasons (SHAP contributions).

**Test results (data it never saw):**

```json
{
  "precision": 0.938,
  "recall": 0.574,
  "false_alarm_hours": 3.0,
  "positives": 317,
  "rows": 51840,
  "roc_auc": 0.899,
  "pr_auc": 0.645,
  "events": 21,
  "events_warned": 11,
  "median_lead_minutes": 30.0,
  "features": [
    "drain_max",
    "drain_mean",
    "drain_rise_30m",
    "drain_rise_60m",
    "rain_now",
    "rain_trend_30m",
    "rain_1h_mm",
    "rain_3h_mm",
    "rain_fc_2h_mm",
    "hour_sin",
    "hour_cos",
    "month_sin",
    "month_cos",
    "is_market",
    "bins_full_now",
    "overflow_bin_hours_24h",
    "overflow_bin_hours_7d"
  ],
  "threshold": 0.4,
  "rule_of_thumb": {
    "precision": 0.464,
    "recall": 0.543,
    "false_alarm_hours": 49.8,
    "positives": 317,
    "rows": 51840,
    "events": 21,
    "events_warned": 13,
    "median_lead_minutes": 15.0
  }
}
```

**Limits:** Few real flood events per year, so the test set has about 20 events; recall will vary. Needs a real rainfall forecast feed (GMet or a weather API).

_Trained on simulated data. Retrain on real readings before use._
