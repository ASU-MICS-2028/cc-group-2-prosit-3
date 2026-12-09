import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "provision_gateways.py"
spec = importlib.util.spec_from_file_location("provision_gateways", SCRIPT)
prov = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prov)


def test_gateways_come_from_seed():
    assert prov.gateways_from_seed(prov.SEED.read_text()) == {"GW-EL-01": "east-legon", "GW-MK-01": "makola"}


def test_plan_names_files_as_the_simulator_expects(tmp_path):
    steps = prov.plan("GW-MK-01", "makola", "sca-dev-gateway", tmp_path)
    assert steps[0][:4] == ["iot", "create-thing", "--thing-name", "GW-MK-01"]
    assert '"zone": "makola"' in steps[0][-1]  # the policy limits publishing to this zone
    assert str(tmp_path / "GW-MK-01.cert.pem") in steps[1]
    assert str(tmp_path / "GW-MK-01.private.key") in steps[1]
    assert steps[2][-1] == steps[3][-1] == "{cert_arn}"


def test_existing_certificate_is_skipped(tmp_path, capsys):
    (tmp_path / "GW-MK-01.cert.pem").write_text("x")
    prov.provision("GW-MK-01", "makola", "p", tmp_path, dry_run=False)  # would call AWS if not skipped
    assert "skipped" in capsys.readouterr().out
