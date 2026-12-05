import pytest

from sca_core.access import Forbidden, Principal, require_role, sensor_scope

AMA = Principal("ama", "U-01")
NADMO = Principal("nadmo", "U-03")
MK_COLLECTOR = Principal("collector", "U-05", zone_id="makola")
CITIZEN = Principal("citizen", device_hash="abc")


def test_ama_sees_everything():
    assert sensor_scope(AMA) == (None, ["air", "bin", "drain", "rain"])
    assert sensor_scope(AMA, zone="makola", type="air") == (["makola"], ["air"])


def test_nadmo_drains_and_rain_only():
    assert sensor_scope(NADMO) == (None, ["drain", "rain"])
    with pytest.raises(Forbidden):
        sensor_scope(NADMO, type="bin")


def test_collector_own_zone_bins_only():
    assert sensor_scope(MK_COLLECTOR) == (["makola"], ["bin"])
    with pytest.raises(Forbidden, match="cannot see drain"):
        sensor_scope(MK_COLLECTOR, type="drain")
    with pytest.raises(Forbidden, match="own zone"):
        sensor_scope(MK_COLLECTOR, zone="east-legon", type="bin")


def test_citizen_no_raw_sensors():
    with pytest.raises(Forbidden):
        sensor_scope(CITIZEN)


def test_require_role():
    require_role(AMA, "ama", "admin")
    with pytest.raises(Forbidden):
        require_role(MK_COLLECTOR, "ama")
