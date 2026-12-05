from datetime import timedelta

import psycopg
import pytest
from psycopg.rows import dict_row

from sca_core.engine import evaluate
from sca_jobs.handler import store_predictions, tick
from tests.conftest import DEMO_NOW


@pytest.fixture
def conn(demo_db_url):
    with psycopg.connect(demo_db_url, row_factory=dict_row) as c:
        yield c


def pending(conn):
    return {
        (r["zone_id"], r["kind"]): r
        for r in conn.execute("SELECT * FROM suggestions WHERE state <> 'rejected' AND state <> 'sent'").fetchall()
    }


def test_storm_day_at_16h_matches_the_dashboard_mock(conn):
    created = evaluate(conn, DEMO_NOW)
    p = pending(conn)
    assert len(created) == len(p)
    mk_flood = p[("makola", "flood")]
    assert mk_flood["severity"] == "danger" and mk_flood["title"] == "Flood warning: Makola Market"
    assert "rain " in mk_flood["evidence"] and "drains above normal" in mk_flood["evidence"]
    assert mk_flood["source"] == "flood-rule-0"
    # Two Makola bins are at or above 90% (BF-MK-03, BF-MK-06): a "watch" task.
    waste = p[("makola", "waste")]
    assert waste["severity"] == "watch" and waste["evidence"] == "2 bins at or above 90% full"
    for row in p.values():
        assert row["draft"]["en"].startswith("AMA ")


def test_running_again_creates_nothing_new(conn):
    evaluate(conn, DEMO_NOW)
    assert evaluate(conn, DEMO_NOW + timedelta(minutes=5)) == []


def test_offline_and_maintenance_sensors_do_not_trigger(conn):
    conn.execute("UPDATE sensors SET in_maintenance = true WHERE zone_id = 'makola' AND type = 'drain'")
    evaluate(conn, DEMO_NOW)
    assert ("makola", "flood") not in pending(conn)


def test_flood_model_used_when_fresh(conn):
    out = store_predictions(
        conn,
        {
            "floodRisk": [
                {
                    "zoneId": "east-legon",
                    "at": "2026-11-24T15:55:00Z",
                    "score": 75,
                    "horizonHours": 6,
                    "confidence": 0.82,
                    "topFactors": ["rain 34 mm/h", "DL-EL-03 rising"],
                    "modelVersion": "flood-0.1",
                }
            ]
        },
    )
    assert out == {"stored": 1, "errors": []}
    evaluate(conn, DEMO_NOW)
    s = pending(conn)[("east-legon", "flood")]
    assert s["source"] == "flood-0.1" and s["confidence"] == 0.82 and s["severity"] == "danger"
    assert s["top_factors"] == ["rain 34 mm/h", "DL-EL-03 rising"]


def test_stale_model_ignored(conn):
    store_predictions(
        conn,
        {
            "floodRisk": [
                {
                    "zoneId": "makola",
                    "at": "2026-11-24T12:00:00Z",
                    "score": 10,
                    "horizonHours": 6,
                    "modelVersion": "flood-0.1",
                }
            ]
        },
    )
    evaluate(conn, DEMO_NOW)
    assert pending(conn)[("makola", "flood")]["source"] == "flood-rule-0"


def test_rejected_is_quiet_for_an_hour_unless_worse(conn):
    evaluate(conn, DEMO_NOW)
    sid = pending(conn)[("makola", "waste")]["id"]
    conn.execute("UPDATE suggestions SET state = 'rejected', updated_at = %s WHERE id = %s", (DEMO_NOW, sid))
    assert ("makola", "waste") not in pending(conn)
    evaluate(conn, DEMO_NOW + timedelta(minutes=30))
    assert ("makola", "waste") not in pending(conn)
    # Fresh readings an hour later, same levels: suggested again.
    conn.execute("UPDATE sensor_state SET last_ts = last_ts + interval '61 minutes'")
    evaluate(conn, DEMO_NOW + timedelta(minutes=61))
    assert ("makola", "waste") in pending(conn)


def test_worse_breaks_the_quiet_period(conn):
    evaluate(conn, DEMO_NOW)
    sid = pending(conn)[("makola", "waste")]["id"]
    conn.execute("UPDATE suggestions SET state = 'rejected', updated_at = %s WHERE id = %s", (DEMO_NOW, sid))
    conn.execute("UPDATE sensor_state SET last_value = 97 WHERE sensor_id LIKE 'BF-MK-%%'")
    evaluate(conn, DEMO_NOW + timedelta(minutes=5))
    assert pending(conn)[("makola", "waste")]["severity"] == "danger"


def test_predictions_validation(conn):
    out = store_predictions(
        conn,
        {
            "floodRisk": [
                {"zoneId": "accra", "at": "2026-11-24T16:00:00Z", "score": 50, "horizonHours": 6, "modelVersion": "x"}
            ],
            "binForecasts": [
                {
                    "sensorId": "BF-MK-02",
                    "at": "2026-11-24T16:00:00Z",
                    "predictedFullAt": "2026-11-24T18:20:00Z",
                    "modelVersion": "bins-0.1",
                },
                {
                    "sensorId": "BF-MK-99",
                    "at": "2026-11-24T16:00:00Z",
                    "predictedFullAt": None,
                    "modelVersion": "bins-0.1",
                },
            ],
            "airForecasts": [
                {
                    "zoneId": "makola",
                    "issuedAt": "2026-11-24T16:00:00Z",
                    "modelVersion": "air-0.1",
                    "hourly": [{"ts": "2026-11-24T17:00:00Z", "pm25": 34, "low": 28, "high": 41}],
                }
            ],
        },
    )
    assert out["stored"] == 2
    assert [e["item"] for e in out["errors"]] == ["floodRisk[0]", "binForecasts[1]"]
    hourly = conn.execute("SELECT hourly FROM air_forecasts").fetchone()["hourly"]
    assert hourly == [{"ts": "2026-11-24T17:00:00Z", "pm25": 34.0, "low": 28.0, "high": 41.0}]


def test_tick_expires_then_evaluates(conn):
    tick(conn, DEMO_NOW)
    out = tick(conn, DEMO_NOW + timedelta(minutes=11))
    expired = {r["id"] for r in conn.execute("SELECT id FROM suggestions WHERE state = 'expired'").fetchall()}
    assert set(out["expired"]) == expired and expired
