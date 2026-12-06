# Bin full-time model bins-1

**Purpose:** Predicts when each bin will reach 100%, so collections can be planned before overflow.

**How it works:** Hour-of-week fill-rate profile per bin, scaled by today's pace over the last 3 hours, integrated forward from the current level.

**Test results (data it never saw):**

```json
{
  "cases": 8013,
  "mae_hours": 2.85,
  "within_1h": 0.508,
  "baseline_straight_line_mae_hours": 9.35
}
```

**Limits:** Assumes this week looks like past weeks; holidays and festivals will be off.

_Trained on simulated data. Retrain on real readings before use._
