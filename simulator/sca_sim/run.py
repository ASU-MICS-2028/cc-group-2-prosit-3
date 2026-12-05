"""Run the simulation.

Examples:
    # The storm day, as fast as possible, into a local database, with a Makola outage during the storm
    uv run sca-sim --transport direct --db postgresql://localhost/sca \\
        --start 2026-11-24T00:00Z --hours 16 --outage makola@14:30-15:10

    # Live, 60x speed (one simulated hour per real minute), printed
    uv run sca-sim --speed 60

    # Live to AWS IoT Core
    uv run --extra mqtt sca-sim --transport mqtt --endpoint xxxx-ats.iot.eu-west-1.amazonaws.com \\
        --ca AmazonRootCA1.pem --certs ./certs --speed 1
"""

import argparse
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as dtime

from .gateway import Gateway
from .transports import DirectTransport, MqttTransport, PrintTransport, Transport

ZONES = ("east-legon", "makola")


@dataclass(frozen=True)
class Outage:
    zone_id: str
    start: dtime
    end: dtime

    @classmethod
    def parse(cls, text: str) -> "Outage":
        """'makola@14:30-15:10'"""
        try:
            zone, span = text.split("@")
            a, b = span.split("-")
            out = cls(zone, dtime.fromisoformat(a), dtime.fromisoformat(b))
        except ValueError as e:
            raise argparse.ArgumentTypeError(f"use zone@HH:MM-HH:MM, not {text!r}") from e
        if zone not in ZONES:
            raise argparse.ArgumentTypeError(f"unknown zone {zone!r}")
        return out

    def active(self, t: datetime) -> bool:
        return self.start <= t.time() < self.end


def simulate(
    transport: Transport,
    start: datetime,
    end: datetime,
    outages: list[Outage] = (),  # type: ignore[assignment]
    speed: float = 0,
    silent: tuple[str, ...] = (),
    log=print,
) -> list[Gateway]:
    """Advance a simulated clock minute by minute from `start` to `end`.

    speed 0 runs as fast as possible; speed N runs N times faster than real time.
    """
    gateways = [Gateway.for_zone(z, start) for z in ZONES]
    for g in gateways:
        for s in g.sensors:
            s.silent = s.spec.sensor_id in silent
    t = start
    while t <= end:
        tick_started = time.monotonic()
        for g in gateways:
            down = any(o.zone_id == g.zone_id and o.active(t) for o in outages)
            if down and g.uplink_up:
                g.set_uplink(False)
                log(f"{t:%H:%M} {g.gateway_id} uplink DOWN: buffering")
            elif not down and not g.uplink_up:
                backlog = g.set_uplink(True)
                log(f"{t:%H:%M} {g.gateway_id} uplink UP: sending {len(backlog)} buffered readings")
                transport.send(g.gateway_id, backlog, t)
            alarms_before = len(g.alarms)
            transport.send(g.gateway_id, g.step(t), t)
            for a in g.alarms[alarms_before:]:
                log(a)
        t += timedelta(minutes=1)
        if speed > 0:
            time.sleep(max(0.0, 60 / speed - (time.monotonic() - tick_started)))
    return gateways


def _time(text: str) -> datetime:
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--transport", choices=["print", "direct", "mqtt"], default="print")
    p.add_argument("--db", help="database URL, for --transport direct")
    p.add_argument("--endpoint", help="AWS IoT Core endpoint, for --transport mqtt")
    p.add_argument("--ca", help="Amazon root CA file, for --transport mqtt")
    p.add_argument("--certs", help="folder with <gatewayId>.cert.pem and .private.key, for --transport mqtt")
    p.add_argument("--start", type=_time, help="simulated start time (default: now)")
    p.add_argument("--hours", type=float, help="how long to simulate (default: until stopped if --speed > 0)")
    p.add_argument("--speed", type=float, default=0, help="0 = as fast as possible; 60 = an hour per minute")
    p.add_argument("--outage", type=Outage.parse, action="append", default=[], help="zone@HH:MM-HH:MM, repeatable")
    p.add_argument("--silent", action="append", default=[], help="a sensor ID that sends nothing, repeatable")
    a = p.parse_args(argv)

    if a.transport == "direct":
        if not a.db:
            p.error("--transport direct needs --db")
        transport: Transport = DirectTransport(a.db)
    elif a.transport == "mqtt":
        if not (a.endpoint and a.ca and a.certs):
            p.error("--transport mqtt needs --endpoint, --ca and --certs")
        transport = MqttTransport(a.endpoint, a.ca, a.certs)
    else:
        transport = PrintTransport()

    start = (a.start or datetime.now(UTC)).replace(second=0, microsecond=0)
    if a.hours is None and a.speed <= 0:
        p.error("give --hours, or --speed to run live until stopped")
    end = start + timedelta(hours=a.hours) if a.hours is not None else datetime.max.replace(tzinfo=UTC)
    log = (lambda m: print(m, file=sys.stderr)) if a.transport == "print" else print
    try:
        gateways = simulate(transport, start, end, a.outage, a.speed, tuple(a.silent), log)
    except KeyboardInterrupt:
        gateways = []
    finally:
        transport.close()
    if isinstance(transport, DirectTransport):
        log(f"stored {transport.stored}, rejected {transport.rejected}")
    for g in gateways:
        if g.dropped:
            log(f"{g.gateway_id}: {g.dropped} readings dropped after 24 hours in the buffer")


if __name__ == "__main__":
    main()
