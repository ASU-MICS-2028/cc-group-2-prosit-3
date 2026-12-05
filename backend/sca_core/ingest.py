"""Turning validated readings into database rows (data contract §3.2 and §4)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .messages import ReadingMessage


def to_row(msg: ReadingMessage, *, received_at: datetime) -> dict[str, Any]:
    """A `readings` table row. Column names are snake_case (contract §1)."""
    return {
        "sensor_id": msg.sensor_id,
        "ts": msg.ts,
        "value": msg.value,
        "battery": msg.battery,
        "seq": msg.seq,
        "buffered": msg.buffered,
        "simulated": msg.simulated,
        "received_at": received_at,
    }


@dataclass(frozen=True)
class SeqCheck:
    duplicate: bool
    missing: int


def check_seq(*, last_seq: int | None, seq: int) -> SeqCheck:
    """Compare a reading's `seq` with the last one stored for the same sensor.

    A repeat is a duplicate the backend should drop. A jump forward means
    messages were lost on the way. A lower `seq` is a late, buffered message:
    keep it; the (sensor_id, ts) primary key stops true duplicates.
    """
    if last_seq is None or seq < last_seq:
        return SeqCheck(duplicate=False, missing=0)
    if seq == last_seq:
        return SeqCheck(duplicate=True, missing=0)
    return SeqCheck(duplicate=False, missing=seq - last_seq - 1)
