# Sensor fault detector anomaly-1

**Purpose:** Flags sensors that are stuck, spiking, drifting or silent, so nobody acts on bad data.

**How it works:** Four statistical rules per sensor (see sca_ml/anomaly.py), scored against the simulator's fault log.

**Test results (data it never saw):**

```json
{
  "stuck": {
    "faults": 51,
    "caught": 40,
    "recall": 0.784
  },
  "spike": {
    "faults": 250,
    "caught": 172,
    "recall": 0.688
  },
  "drift": {
    "faults": 37,
    "caught": 15,
    "recall": 0.405
  },
  "dropout": {
    "faults": 85,
    "caught": 85,
    "recall": 1.0
  },
  "detections": 337,
  "precision": 0.938
}
```

**Limits:** Drift is only checked for drains.

_Trained on simulated data. Retrain on real readings before use._
