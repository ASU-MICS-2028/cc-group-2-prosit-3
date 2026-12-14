"""Give each device its AWS IoT identity: a thing, an X.509 certificate and the right IoT policy.

    python provision_iot.py --stage demo --out certs/            # every gateway + sim control + bridge
    python provision_iot.py --stage demo --out certs/ GW-MK-01   # just one
    python provision_iot.py --stage demo --out certs/ --dry-run  # print the AWS calls, change nothing

Devices:
  GW-..             one per gateway in shared/registry.json, policy sca-<stage>-gateway, attribute zone
  sca-sim-control   the simulator's control client (demo clock), policy sca-<stage>-sim-control
  sca-bridge        Mosquitto on the server, bridging IoT Core in, policy sca-<stage>-bridge

Needs the AWS CLI, logged in to the account of the managed stack (stack.yaml). Writes
<out>/<id>.cert.pem and <out>/<id>.private.key (mode 600), the names the simulator's
--tls-cert-dir and mosquitto-bridge.conf expect. The private keys never leave this machine and
must never be committed (*.pem and *.key are in .gitignore). AWS keeps only the certificate.
Running it again skips devices that already have certificate files, so it is safe to repeat.

Adapted from Alice's backend/initial branch (backend/scripts/provision_gateways.py).
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[3] / "shared" / "registry.json"


def devices(stage: str) -> dict[str, tuple[str, str | None]]:
    """{thing name: (policy name, zone or None)}"""
    reg = json.loads(REGISTRY.read_text())
    out: dict[str, tuple[str, str | None]] = {
        g["id"]: (f"sca-{stage}-gateway", g["zoneId"]) for g in reg["gateways"]}
    out["sca-sim-control"] = (f"sca-{stage}-sim-control", None)
    out["sca-bridge"] = (f"sca-{stage}-bridge", None)
    return out


def plan(thing: str, policy: str, zone: str | None, out: Path) -> list[list[str]]:
    """The AWS CLI calls for one device. `{cert_arn}` is filled in from the certificate call."""
    cert, key = out / f"{thing}.cert.pem", out / f"{thing}.private.key"
    create = ["iot", "create-thing", "--thing-name", thing]
    if zone:
        create += ["--attribute-payload", json.dumps({"attributes": {"zone": zone}})]
    return [
        create,
        ["iot", "create-keys-and-certificate", "--set-as-active",
         "--certificate-pem-outfile", str(cert), "--private-key-outfile", str(key)],
        ["iot", "attach-policy", "--policy-name", policy, "--target", "{cert_arn}"],
        ["iot", "attach-thing-principal", "--thing-name", thing, "--principal", "{cert_arn}"],
    ]


def aws(args: list[str]) -> dict:
    res = subprocess.run(["aws", *args, "--output", "json"], check=True, capture_output=True, text=True)  # noqa: S603, S607
    return json.loads(res.stdout or "{}")


def thing_exists(thing: str) -> bool:
    try:
        aws(["iot", "describe-thing", "--thing-name", thing])
        return True
    except subprocess.CalledProcessError:
        return False


def provision(thing: str, policy: str, zone: str | None, out: Path, dry_run: bool) -> None:
    if (out / f"{thing}.cert.pem").exists():
        print(f"{thing}: certificate files already in {out}, skipped")
        return
    steps = plan(thing, policy, zone, out)
    if dry_run:
        for s in steps:
            print("aws " + shlex.join(s))
        return
    if not thing_exists(thing):
        aws(steps[0])
    cert_arn = aws(steps[1])["certificateArn"]
    (out / f"{thing}.private.key").chmod(0o600)
    for s in steps[2:]:
        aws([a.replace("{cert_arn}", cert_arn) for a in s])
    print(f"{thing}{f' ({zone})' if zone else ''}: certificate {cert_arn.rsplit('/', 1)[-1][:12]}… -> {policy}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--stage", default="demo", help="the stack's Stage parameter")
    p.add_argument("--out", type=Path, default=Path("certs"), help="folder for certificates and keys")
    p.add_argument("--dry-run", action="store_true", help="print the AWS CLI calls, change nothing")
    p.add_argument("things", nargs="*", help="device ids (default: all)")
    a = p.parse_args()

    known = devices(a.stage)
    unknown = [t for t in a.things if t not in known]
    if unknown:
        sys.exit(f"unknown device: {', '.join(unknown)} (known: {', '.join(known)})")
    os.umask(0o077)  # key files are private from the moment the CLI writes them
    a.out.mkdir(parents=True, exist_ok=True)
    for t in a.things or known:
        provision(t, *known[t], a.out, a.dry_run)
    if not a.dry_run:
        print("\nNext:")
        print("  aws iot describe-endpoint --endpoint-type iot:Data-ATS     # IOT_ENDPOINT")
        print("  curl -sO https://www.amazontrust.com/repository/AmazonRootCA1.pem")


if __name__ == "__main__":
    main()
