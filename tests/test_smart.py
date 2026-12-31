"""Tests for Beszel S.M.A.R.T. sensors."""

from unittest.mock import MagicMock

import pytest

from custom_components.beszel.entity import create_entities
from custom_components.beszel.smart import find_smart_sensors


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        pytest.param([{"n": "PercentageUsed", "rv": 65}], [35], id="nvme"),
        pytest.param(
            [{"n": "Wear_Leveling_Count", "v": 98, "rv": 123}], [98], id="sata"
        ),
        pytest.param(
            [{"n": "Wear_Leveling_Count", "v": 200, "rv": 0}], [], id="sata-above-100"
        ),
        pytest.param(
            [
                {"n": "Wear_Leveling_Count", "v": 200, "rv": 0},
                {"n": "Media_Wearout_Indicator", "v": 97, "rv": 0},
            ],
            [97],
            id="sata-above-100-falls-through",
        ),
        pytest.param(
            [{"id": 5, "v": 100}, {"n": "PercentageUsed", "rv": 65}],
            [35],
            id="missing-name",
        ),
        pytest.param(
            [
                {"n": "DeviceLifeTimeEstA", "rv": 1},
                {"n": "DeviceLifeTimeEstB", "rv": 1},
            ],
            [90],
            id="emmc",
        ),
        pytest.param([{"n": "Power_On_Hours", "v": 70, "rv": 26995}], [], id="hdd"),
    ],
)
def test_remaining_life_only_for_disks_that_report_it(attributes, expected):
    """Disks with a known wear attribute get a remaining life sensor."""
    coordinator = MagicMock()
    coordinator.data = {
        "system": {"smart_devices": {"disk": {"attributes": attributes}}}
    }
    sensors = create_entities(coordinator, set(), find_smart_sensors)
    assert [sensor.native_value for sensor in sensors] == expected
