from datetime import UTC, datetime

from sca_core.ingest import SeqCheck, check_seq, to_row
from sca_core.messages import ReadingMessage

RECEIVED = datetime(2026, 11, 24, 16, 0, 5, tzinfo=UTC)

READING = ReadingMessage.model_validate(
    {
        "v": 1,
        "sensorId": "DL-MK-02",
        "type": "drain",
        "zoneId": "makola",
        "ts": "2026-11-24T16:00:00Z",
        "value": 89,
        "unit": "percent",
        "battery": 69,
        "seq": 10422,
        "gatewayId": "GW-MK-01",
        "buffered": False,
        "simulated": True,
    }
)


def test_to_row_uses_snake_case_db_columns():
    row = to_row(READING, received_at=RECEIVED)
    assert row == {
        "sensor_id": "DL-MK-02",
        "ts": datetime(2026, 11, 24, 16, 0, tzinfo=UTC),
        "value": 89,
        "battery": 69,
        "seq": 10422,
        "buffered": False,
        "simulated": True,
        "received_at": RECEIVED,
    }


def test_first_message_from_sensor():
    assert check_seq(last_seq=None, seq=5) == SeqCheck(duplicate=False, missing=0)


def test_next_in_order():
    assert check_seq(last_seq=10421, seq=10422) == SeqCheck(duplicate=False, missing=0)


def test_gap_counts_missing_messages():
    assert check_seq(last_seq=10418, seq=10422) == SeqCheck(duplicate=False, missing=3)


def test_repeat_is_duplicate():
    assert check_seq(last_seq=10422, seq=10422).duplicate


def test_older_seq_is_not_counted_as_gap():
    # A late buffered message can arrive after newer ones. It is not a duplicate
    # by seq alone (the DB primary key catches true repeats), and it is not a gap.
    assert check_seq(last_seq=10422, seq=10400) == SeqCheck(duplicate=False, missing=0)
