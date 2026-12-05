"""Load a demo storm day into a database through the real ingest path.

    uv run python scripts/load_demo.py postgresql://sca:sca@localhost:5433/sca
    uv run python scripts/load_demo.py URL --date 2026-11-24 --until 16:00

By default it loads today (UTC) up to now, so the dashboard looks "live".
"""

import argparse
from datetime import UTC, datetime, time

import psycopg

from sca_core.demo import messages
from sca_core.store import ingest_batch


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("database_url")
    p.add_argument("--date", help="UTC date, YYYY-MM-DD (default: today)")
    p.add_argument("--until", help="UTC time HH:MM (default: now, or 23:59 for a past date)")
    a = p.parse_args()

    now = datetime.now(UTC)
    day = datetime.fromisoformat(a.date).date() if a.date else now.date()
    start = datetime.combine(day, time(0, 0), UTC)
    if a.until:
        end = datetime.combine(day, time.fromisoformat(a.until), UTC)
    else:
        end = min(now, datetime.combine(day, time(23, 59), UTC))

    batch = list(messages(start, end))
    with psycopg.connect(a.database_url) as conn:
        r = ingest_batch(conn, batch, received_at=end)
    print(
        f"{start:%Y-%m-%d %H:%M} to {end:%H:%M} UTC: stored {r.stored}, "
        f"duplicates {r.duplicates}, rejected {len(r.rejected)}"
    )
    for rej in r.rejected[:5]:
        print("  rejected:", rej.reason)


if __name__ == "__main__":
    main()
