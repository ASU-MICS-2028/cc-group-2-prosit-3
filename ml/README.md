# ml/

Prediction models, sensor fault detection, citizen report sorting, and the AI coordinator that turns
all of it into suggestions for AMA officers. All trained and tested on **simulated** data.

```
sca_ml/
  data.py         readings -> 15-minute grid (latest value per slot, carried forward 45 min)
  flood.py        flood risk: P(any drain in the zone >= 80% within 2 h), LightGBM + calibration + reasons
  bins.py         when each bin will be full: hour-of-week fill-rate profile x today's pace
  air.py          PM2.5 for the next 48 hours, with a likely range (quantile models)
  anomaly.py      stuck / spike / drift / silent sensors
  reports_nlp.py  citizen notes -> drain / bin / burning / other, and urgency
  registry.py     model files, versions, production vs shadow, model cards
  train.py        trains and tests everything (time-ordered split, never shuffled)
  routing.py      collection routes with Google OR-Tools (priorities, skipping penalties, shift limit)
  coordinator.py  flood, waste and air agents that coordinate and write suggestions (never send anything)
  worker.py       every 15 minutes: predict, check sensors, sort reports, coordinate
  twin.py         digital twin: today's collection routine vs the AI plan on the same weather
artifacts/        trained models, their test results (metrics.json) and model cards (card.md)
```

## Results on data the models never saw (last 9 months of 4 simulated years)

| Model | Result | Compared with |
|---|---|---|
| Flood risk (`flood-1`, production) | precision **0.91**, recall 0.65, ROC-AUC 0.90, median warning **52 min** before a drain hits 80%, 5 false-alarm hours | rule "a drain is already at 60%": precision 0.46, 15 min warning, 50 false-alarm hours |
| Flood risk (`flood-2`, shadow: + litter features) | precision 0.94, recall 0.57, AUC 0.90 | did **not** beat flood-1, so it runs in shadow |
| Bin full time (`bins-1`) | mean error **2.9 h** | straight line through the last 2 h: 9.4 h |
| Air 48 h (`air-1`) | MAE 4.3-4.4 µg/m³, right health band **87%** of the time, 80% of values inside the predicted range | persistence 10-11, same hour yesterday 6.3 |
| Sensor faults (`anomaly-1`) | silent 100%, stuck 78%, spike 69%, drift 41% (drains only); **94%** of alarms are real faults | simulator's fault log |
| Citizen reports (`reports-1`) | category 70%, urgent recall 78% on **unseen** wordings | template-generated notes: retrain on real reports |

Full numbers: `artifacts/summary.json`; each model's card: `artifacts/<name>/<version>/card.md`.

## Digital twin (60 days of rainy season, same weather, same number of bin pick-ups)

`sca-ml twin --days 60 --start 2026-05-01` → `artifacts/twin.json`

| | Today's routine | AI plan | Change |
|---|---|---|---|
| Overflowing bin-hours | 5,773 | 4,410 | **−24%** |
| Bin-hours burning (smoke) | 480 | 233 | **−51%** |
| Mean PM2.5 at Makola (µg/m³) | 45.0 | 42.1 | −6% |
| Drain overflow hours | 24.3 | 23.7 | −2.5% |
| Truck km | 431 | 626 | **+45%** (two smaller rounds a day in Makola) |

Fewer overflows and much less burning for the same pick-ups; the cost is more driving. Floods barely
change in two months because drain blockage builds up over seasons, not weeks.

## Run

```bash
pip install -e ../backend -e ../simulator -e ".[dev]"
sca-sim backfill --days 1460 --out ../data/history.csv.gz --truth ../data/truth.csv.gz   # ~7 min
sca-ml train --data ../data        # ~90 s, writes artifacts/
sca-ml publish                     # copies versions + results into the database (API: GET /api/v1/models)
sca-ml worker                      # follows the simulator clock; writes predictions and suggestions
pytest
```

## How this maps to the brief (Week 2)

| Brief | Here |
|---|---|
| Flood risk / waste / air quality models | `flood.py`, `bins.py`, `air.py` |
| Anomaly detection | `anomaly.py`, scored against injected faults |
| NLP for complaints | `reports_nlp.py` (English, Pidgin, some Twi/Ga words) |
| Pipeline orchestration | `worker.py` (local loop; on AWS an EventBridge-scheduled Lambda) |
| Model versioning | `registry.py` + `models` table |
| Real-time inference | every 15 minutes of platform time |
| A/B testing | `flood-2` runs in shadow next to `flood-1`; both are stored in `flood_risk` |
| Monitoring and retraining | officer rejections and reasons in the audit log; `sca-ml train` + `publish` swap versions without restarting the worker |
| Traffic computer vision, energy, water, satellite, social media | not built: no data partners; out of the project's scope (see README) |
