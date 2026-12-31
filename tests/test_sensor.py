"""Tests for Beszel sensors."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import UnitOfInformation, UnitOfTime
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.beszel.const import DOMAIN
from custom_components.beszel.entity import create_entities
from custom_components.beszel.sensor import (
    SENSOR_FINDERS,
    BeszelSensor,
    async_setup_entry,
)


class TestBeszelSensor:
    """Exercise Beszel sensor discovery behaviour."""

    def test_binary_capacities_match_existing_decimal_units_and_keep_ids(self):
        """Correct capacities without changing recorder identities or missing data."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        stats = {"m": 1, "efs": {"data": {"d": 1}}, "g": {"0": {"mt": 1}}}
        coordinator.data = {"system": {"stats": stats}}
        by_id = {
            sensor.unique_id: sensor
            for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        }
        for suffix in ["m", "efs_data_d"]:
            sensor = by_id["beszel_entry_system_stats_" + suffix]
            assert sensor.native_value == 1.073741824
            assert sensor.native_unit_of_measurement == UnitOfInformation.GIGABYTES
        gpu = by_id["beszel_entry_system_stats_g_0_mt"]
        assert gpu.native_value == 1.048576
        assert gpu.native_unit_of_measurement == UnitOfInformation.MEGABYTES
        stats["m"] = None
        stats["g"]["0"]["mt"] = None
        assert by_id["beszel_entry_system_stats_m"].native_value is None
        assert gpu.native_value is None

    @pytest.mark.parametrize(
        "status, age, expected",
        [
            ("up", 0, True),
            ("up", 300, True),
            ("up", 301, False),
            ("down", 0, False),
            ("up", -1, False),
            ("up", None, False),
            ("up", "invalid", False),
        ],
    )
    def test_statistics_availability_uses_native_source_age(
        self, status, age, expected
    ):
        """Only fresh samples from online systems are available."""
        now = dt_util.utcnow()
        created = (
            (now - timedelta(seconds=age)).isoformat() if isinstance(age, int) else age
        )
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        coordinator.data = {
            "system": {"status": status, "stats_created": created, "stats": {"cpu": 10}}
        }
        sensor = next(
            sensor
            for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
            if sensor.unique_id.endswith("_stats_cpu")
        )
        with patch("custom_components.beszel.sensor.dt_util.utcnow", return_value=now):
            assert sensor.available is expected
        assert sensor.native_value == 10

    @pytest.mark.parametrize(("status", "expected"), [("up", True), ("down", False)])
    def test_info_is_unavailable_while_a_system_is_down(self, status, expected):
        """A system that is down keeps its status but no stale details."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        coordinator.data = {"system": {"status": status, "info": {"u": 60, "dt": 40}}}
        sensors = {
            sensor.entity_description.translation_key: sensor.available
            for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        }
        assert sensors == {
            "dashboard_temperature": expected,
            "status": True,
            "uptime": expected,
        }

    @pytest.mark.parametrize(
        ("stats", "expected"),
        [
            (
                {"efs": {"data": {"rb": 1048576, "wb": 524288}}},
                {"efs_data_r": 1.048576, "efs_data_w": 0.524288},
            ),
            (
                {"efs": {"data": {"rb": 0, "wb": 0, "r": 1, "w": 2}}},
                {"efs_data_r": 0, "efs_data_w": 0},
            ),
            (
                {"b": [2097152, 1048576], "dio": [524288, 262144]},
                {"ns": 2.097152, "nr": 1.048576, "dr": 0.524288, "dw": 0.262144},
            ),
            ({"b": [0, 1000]}, {"ns": 0, "nr": 0.001}),
        ],
    )
    def test_data_rates_read_byte_counters(self, stats, expected):
        """Byte rates become MB/s under the existing entity IDs."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        coordinator.data = {"system": {"stats": stats}}
        by_id = {
            sensor.unique_id: sensor
            for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        }
        assert {
            suffix: by_id[f"beszel_entry_system_stats_{suffix}"].native_value
            for suffix in expected
        } == expected

    def test_sensor_discovery_uses_reported_values_and_scoped_ids(self):
        """Discovery omits missing rates and scopes identifiers."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        coordinator.data = {
            "system": {
                "id": "system",
                "name": "Server",
                "status": "up",
                "info": {"u": 90},
                "stats": {"cpu": 12.5},
            }
        }
        sensors = create_entities(coordinator, set(), *SENSOR_FINDERS)
        unique_ids = {sensor.unique_id for sensor in sensors}
        assert "beszel_entry_system_stats_cpu" in unique_ids
        assert "beszel_entry_system_stats_dr" not in unique_ids
        assert "beszel_entry_system_stats_dw" not in unique_ids
        uptime = next(
            sensor for sensor in sensors if sensor.unique_id.endswith("_info_u")
        )
        status = next(
            sensor for sensor in sensors if sensor.unique_id.endswith("_status_status")
        )
        assert uptime.device_class is SensorDeviceClass.DURATION
        assert uptime.native_unit_of_measurement is UnitOfTime.SECONDS
        assert uptime.native_value == 90
        assert uptime.device_info.identifiers == {("beszel", "entry_system")}
        assert uptime.translation_key == "uptime"
        assert status.native_value == "up"
        assert status.options == ["down", "paused", "pending", "unknown", "up"]
        for value in ("UP", "rebooting", None):
            coordinator.data["system"]["status"] = value
            assert status.native_value == ("up" if value == "UP" else "unknown")

    def test_malformed_nested_data_is_unavailable(self):
        """Null and malformed nested values do not interrupt discovery."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        coordinator.data = {
            "system": {
                "id": "system",
                "name": "Server",
                "info": None,
                "status": "up",
                "stats": {"efs": {"disk": None}, "g": {"0": None}, "t": []},
            }
        }
        sensors = create_entities(coordinator, set(), *SENSOR_FINDERS)
        assert {sensor.unique_id for sensor in sensors} == {
            "beszel_entry_system_status_status"
        }

    def test_nested_sensors_keep_ids_metadata_and_live_values(self):
        """Filesystem and GPU discovery retain their distinct data and names."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        stats = {
            "efs": {"data": {"d": 100, "du": 40}},
            "g": {"0": {"n": "Graphics", "u": 25}, "1": {"u": 0}},
        }
        coordinator.data = {"system": {"stats": stats}}
        sensors = create_entities(coordinator, set(), *SENSOR_FINDERS)
        by_id = {sensor.unique_id: sensor for sensor in sensors}
        filesystem = by_id["beszel_entry_system_stats_efs_data_d"]
        gpu = by_id["beszel_entry_system_stats_g_0_u"]
        fallback_gpu = by_id["beszel_entry_system_stats_g_1_u"]
        assert filesystem.native_value == pytest.approx(107.3741824)
        assert filesystem.translation_placeholders == {"filesystem": "data"}
        assert gpu.native_value == 25
        assert gpu.translation_placeholders == {"gpu": "Graphics"}
        assert gpu.translation_key == "gpu_usage"
        assert gpu.native_unit_of_measurement == "%"
        assert fallback_gpu.native_value == 0
        assert fallback_gpu.translation_placeholders == {"gpu": "1"}
        stats["g"]["0"]["u"] = None
        assert gpu.native_value is None
        assert create_entities(coordinator, set(by_id), *SENSOR_FINDERS) == []

    def test_new_metrics_are_discovered_on_later_data(self):
        """A later coordinator snapshot exposes newly reported metrics."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        coordinator.data = {
            "system": {
                "id": "system",
                "name": "Server",
                "status": "up",
                "info": {},
                "stats": {},
            }
        }
        initial_ids = {
            sensor.unique_id
            for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        }
        coordinator.data["system"]["stats"] = {
            "dio": [1, 2],
            "dios": [1, 2, 3, 4, 5, 6],
        }
        later_ids = {
            sensor.unique_id
            for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        }
        assert "beszel_entry_system_stats_dr" not in initial_ids
        assert "beszel_entry_system_stats_dr" in later_ids
        assert "beszel_entry_system_stats_disk_io_utilisation_percent" in later_ids

    async def test_platform_adds_new_metrics_after_setup(self, hass):
        """The coordinator listener adds a metric that appears after setup."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        coordinator.data = {
            "system": {
                "id": "system",
                "name": "Server",
                "status": "up",
                "info": {},
                "stats": {},
            }
        }
        entry = MockConfigEntry(domain=DOMAIN, entry_id="entry")
        entry.add_to_hass(hass)
        entry.runtime_data = coordinator

        def register(entities):
            for entity in entities:
                er.async_get(hass).async_get_or_create(
                    "sensor", DOMAIN, entity.unique_id, config_entry=entry
                )

        async_add_entities = MagicMock(side_effect=register)
        await async_setup_entry(hass, entry, async_add_entities)
        initial_entities = async_add_entities.call_args.args[0]
        assert {entity.unique_id for entity in initial_entities} == {
            "beszel_entry_system_status_status"
        }
        coordinator.data["system"]["stats"] = {"cpu": 12.5}
        listener = coordinator.async_add_listener.call_args.args[0]
        listener()
        later_entities = async_add_entities.call_args.args[0]
        assert {entity.unique_id for entity in later_entities} == {
            "beszel_entry_system_stats_cpu"
        }
        with patch(
            "custom_components.beszel.sensor.BeszelSensor", wraps=BeszelSensor
        ) as sensor_class:
            listener()
        constructed = {call.args[2] for call in sensor_class.call_args_list}
        assert constructed.isdisjoint(
            {"beszel_entry_system_stats_cpu", "beszel_entry_system_status_status"}
        )
        assert async_add_entities.call_count == 2

    async def test_device_details_follow_system_changes(self, hass):
        """Coordinator updates refresh an existing device's Beszel metadata."""
        coordinator = MagicMock()
        coordinator.config_entry.entry_id = "entry"
        coordinator.data = {
            "system": {
                "id": "system",
                "name": "Old Name",
                "status": "up",
                "info": {},
                "stats": {},
            }
        }
        entry = MockConfigEntry(domain=DOMAIN, entry_id="entry")
        entry.add_to_hass(hass)
        entry.runtime_data = coordinator
        await async_setup_entry(hass, entry, MagicMock())
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id="entry",
            identifiers={(DOMAIN, "entry_system")},
            name="Old Name",
        )
        other_entry = MockConfigEntry(domain=DOMAIN)
        other_entry.add_to_hass(hass)
        other_device = dr.async_get(hass).async_get_or_create(
            config_entry_id=other_entry.entry_id,
            identifiers={(DOMAIN, "entry_system")},
            name="Other Hub",
        )
        coordinator.data["system"].update(
            {"name": "New Name", "info": {"os": 0, "v": "1.2.3"}}
        )
        listener = coordinator.async_add_listener.call_args_list[0].args[0]
        listener()
        device = dr.async_get(hass).async_get(device.id)
        assert device.model == "Linux"
        assert device.name == "New Name"
        assert device.sw_version == "1.2.3"
        assert dr.async_get(hass).async_get(other_device.id).name == "Other Hub"


def test_missing_operating_system_is_none():
    """An existing OS sensor exposes missing and unrecognised values as None."""
    coordinator = MagicMock()
    coordinator.config_entry.entry_id = "entry"
    coordinator.data = {"system": {"info": {"os": 0}}}
    sensor = next(
        sensor
        for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        if sensor.unique_id.endswith("_info_os")
    )
    assert sensor.native_value == "Linux"
    for info in ({}, {"os": None}, {"os": 99}):
        coordinator.data["system"]["info"] = info
        assert sensor.native_value is None
        assert "model" not in sensor.device_info.as_dict()
        assert not any(
            sensor.unique_id.endswith("_info_os")
            for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        )


def test_unnamed_gpus_keep_positional_ids_across_key_changes():
    """GPUs named "N/A" under changing keys keep one set of IDs and names."""
    coordinator = MagicMock()
    coordinator.config_entry.entry_id = "entry"

    def stats(small, large):
        return {
            "g": {
                small: {"n": f"N/A {small}", "mt": 1024, "u": 1},
                large: {"n": f"N/A {large}", "mt": 16368, "u": 2},
                "card0": {"n": "AMD Radeon AI PRO R9700", "mt": 32624, "u": 3},
            },
            "t": {
                f"N/A {small}": 46,
                f"N/A {large}": 44,
                "AMD Radeon AI PRO R9700": 50,
                "amdgpu_edge": 45,
            },
        }

    coordinator.data = {"system": {"stats": stats("12798", "19765")}}
    sensors = create_entities(coordinator, set(), *SENSOR_FINDERS)
    by_id = {
        sensor.unique_id.removeprefix("beszel_entry_system_"): sensor
        for sensor in sensors
    }
    assert {key for key in by_id if "_g_" in key or "temperature" in key} == {
        "stats_g_card0_mt",
        "stats_g_card0_u",
        "stats_g_placeholder_1_mt",
        "stats_g_placeholder_1_u",
        "stats_g_placeholder_2_mt",
        "stats_g_placeholder_2_u",
        "temperature_AMD Radeon AI PRO R9700",
        "temperature_amdgpu_edge",
        "temperature_placeholder_gpu_1",
        "temperature_placeholder_gpu_2",
    }
    named = by_id["stats_g_card0_u"]
    large = by_id["stats_g_placeholder_1_u"]
    small = by_id["stats_g_placeholder_2_u"]
    large_temperature = by_id["temperature_placeholder_gpu_1"]
    small_temperature = by_id["temperature_placeholder_gpu_2"]
    assert named.translation_placeholders == {"gpu": "AMD Radeon AI PRO R9700"}
    assert large.translation_placeholders == {"gpu": "GPU 1"}
    assert small.translation_placeholders == {"gpu": "GPU 2"}
    assert large_temperature.translation_placeholders == {"temperature": "GPU 1"}
    assert small_temperature.translation_placeholders == {"temperature": "GPU 2"}
    assert (named.native_value, large.native_value, small.native_value) == (3, 2, 1)
    assert (large_temperature.native_value, small_temperature.native_value) == (44, 46)

    # The keys change and swap their numeric order; nothing new is discovered.
    coordinator.data = {"system": {"stats": stats("30001", "12545")}}
    known = {sensor.unique_id for sensor in sensors}
    assert create_entities(coordinator, known, *SENSOR_FINDERS) == []
    assert (large.native_value, small.native_value) == (2, 1)
    assert (large_temperature.native_value, small_temperature.native_value) == (44, 46)

    # A single unnamed GPU is not suffixed by Beszel and takes the first position.
    coordinator.data = {
        "system": {"stats": {"g": {"777": {"n": "N/A", "u": 9}}, "t": {"N/A": 60}}}
    }
    assert create_entities(coordinator, known, *SENSOR_FINDERS) == []
    assert (large.native_value, large_temperature.native_value) == (9, 60)
    assert (small.native_value, small_temperature.native_value) == (None, None)


def test_temperature_names_follow_the_cpu_thermal_rule():
    """Only CPU thermal zones use the CPU name; other keys keep readable names."""
    coordinator = MagicMock()
    coordinator.config_entry.entry_id = "entry"
    coordinator.data = {
        "system": {
            "stats": {
                "t": {
                    "amd gpu (15e7)": 50,
                    "amdgpu_edge": 45,
                    "cpu_thermal": 40,
                    "nvme_composite": 30,
                }
            }
        }
    }
    by_key = {
        sensor.unique_id.rsplit("_temperature_", 1)[1]: sensor
        for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        if "_temperature_" in sensor.unique_id
    }
    assert by_key["cpu_thermal"].translation_key == "cpu_temperature"
    assert by_key["nvme_composite"].translation_key == "temperature"
    assert {
        key: sensor.translation_placeholders["temperature"]
        for key, sensor in by_key.items()
        if key != "cpu_thermal"
    } == {
        "amd gpu (15e7)": "AMD GPU (15e7)",
        "amdgpu_edge": "AMDGPU Edge",
        "nvme_composite": "NVMe Composite",
    }


@pytest.mark.parametrize(
    ("info", "expected"),
    [
        (
            {"sv": [0, 0], "pu": [0, 0], "dt": 0},
            {
                "services": 0,
                "failed_services": 0,
                "package_updates": 0,
                "security_updates": 0,
                "dt": 0,
            },
        ),
        (
            {"sv": [12, 1], "pu": [7]},
            {"services": 12, "failed_services": 1, "package_updates": 7},
        ),
        ({"sv": [], "pu": None}, {}),
    ],
)
def test_summary_metrics_preserve_zero_and_omit_missing_values(info, expected):
    """An omitted security count is unknown, even when total updates are known."""
    coordinator = MagicMock()
    coordinator.config_entry.entry_id = "entry"
    coordinator.data = {"system": {"info": info}}
    sensors = {
        sensor.entity_description.key: sensor
        for sensor in create_entities(coordinator, set(), *SENSOR_FINDERS)
        if sensor.entity_description.data_source == "info"
    }
    assert {key: sensor.native_value for key, sensor in sensors.items()} == expected
    coordinator.data["system"]["info"] = {}
    assert all(sensor.native_value is None for sensor in sensors.values())
