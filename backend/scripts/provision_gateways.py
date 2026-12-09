"""Give each edge gateway its AWS IoT identity: a thing, an X.509 certificate and the gateway policy.

    python scripts/provision_gateways.py --policy sca-dev-gateway --out certs/            # all gateways in seed.sql
    python scripts/provision_gateways.py --policy sca-dev-gateway --out certs/ GW-MK-01   # just one
    python scripts/provision_gateways.py --policy sca-dev-gateway --out certs/ --dry-run  # show the AWS calls only

Needs the AWS CLI, logged in to the account the SAM stack is in. The policy name is the
stack's `GatewayPolicyName` output. Each thing gets a `zone` attribute: the policy uses it
so a gateway can publish only to its own zone's topics.

Writes `<out>/<gateway>.cert.pem` and `<out>/<gateway>.private.key` (mode 600), the names
the simulator's MQTT transport expects. **The private keys never leave this machine and
must never be committed** (`certs/` is in .gitignore). AWS keeps only the certificate.
Running it again skips gateways that already have certificate files, so it is safe to repeat.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

SEED = Path(__file__).resolve().parent.parent / "db" / "seed.sql"
GATEWAY_ROW = re.compile(r"\('(GW-[A-Z]{2}-\d{2})',\s*'([a-z-]+)'\)")


def gateways_from_seed(sql: str) -> dict[str, str]:
    """{gateway id: zone id} from the `INSERT INTO gateways` rows."""
    block = sql.split("INSERT INTO gateways", 1)[1].split(";", 1)[0]
    return dict(GATEWAY_ROW.findall(block))


def plan(gateway: str, zone: str, policy: str, out: Path) -> list[list[str]]:
    """The AWS CLI calls for one gateway. `{cert_arn}` is filled in from the certificate call."""
    cert, key = out / f"{gateway}.cert.pem", out / f"{gateway}.private.key"
    return [
        ["iot", "create-thing", "--thing-name", gateway,
         "--attribute-payload", json.dumps({"attributes": {"zone": zone}})],
        ["iot", "create-keys-and-certificate", "--set-as-active",
         "--certificate-pem-outfile", str(cert), "--private-key-outfile", str(key)],
        ["iot", "attach-policy", "--policy-name", policy, "--target", "{cert_arn}"],
        ["iot", "attach-thing-principal", "--thing-name", gateway, "--principal", "{cert_arn}"],
    ]  # fmt: skip


def aws(args: list[str]) -> dict:
    out = subprocess.run(["aws", *args, "--output", "json"], check=True, capture_output=True, text=True)  # noqa: S603, S607
    return json.loads(out.stdout or "{}")


def thing_exists(gateway: str) -> bool:
    try:
        aws(["iot", "describe-thing", "--thing-name", gateway])
        return True
    except subprocess.CalledProcessError:
        return False


def provision(gateway: str, zone: str, policy: str, out: Path, dry_run: bool) -> None:
    if (out / f"{gateway}.cert.pem").exists():
        print(f"{gateway}: certificate files already in {out}, skipped")
        return
    steps = plan(gateway, zone, policy, out)
    if dry_run:
        for s in steps:
            print("aws " + shlex.join(s))
        return
    if not thing_exists(gateway):
        aws(steps[0])
    cert_arn = aws(steps[1])["certificateArn"]
    (out / f"{gateway}.private.key").chmod(0o600)
    for s in steps[2:]:
        aws([a.replace("{cert_arn}", cert_arn) for a in s])
    print(f"{gateway} ({zone}): certificate {cert_arn.rsplit('/', 1)[-1][:12]}… attached to {policy}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--policy", required=True, help="IoT policy name (stack output GatewayPolicyName)")
    p.add_argument("--out", type=Path, default=Path("certs"), help="folder for certificates and keys")
    p.add_argument("--dry-run", action="store_true", help="print the AWS CLI calls, change nothing")
    p.add_argument("gateways", nargs="*", help="gateway ids (default: every gateway in db/seed.sql)")
    a = p.parse_args()

    known = gateways_from_seed(SEED.read_text())
    unknown = [g for g in a.gateways if g not in known]
    if unknown:
        sys.exit(f"not in db/seed.sql: {', '.join(unknown)}")
    os.umask(0o077)  # key files are private from the moment the CLI writes them
    a.out.mkdir(parents=True, exist_ok=True)
    for g in a.gateways or known:
        provision(g, known[g], a.policy, a.out, a.dry_run)
    if not a.dry_run:
        print("\nNext, for the simulator's MQTT transport:")
        print("  aws iot describe-endpoint --endpoint-type iot:Data-ATS   # the --endpoint")
        print("  curl -O https://www.amazontrust.com/repository/AmazonRootCA1.pem   # the --ca file")


if __name__ == "__main__":
    main()
