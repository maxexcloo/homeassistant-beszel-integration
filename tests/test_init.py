"""Tests for Beszel integration setup."""

from unittest.mock import AsyncMock, PropertyMock, patch

import pytest
from homeassistant.const import EntityCategory
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.beszel import async_remove_config_entry_device
from custom_components.beszel.api import BeszelApiAuthError
from custom_components.beszel.const import CONF_CONTAINERS, CONF_NETWORK_PROBES, DOMAIN
from custom_components.beszel.diagnostics import async_get_config_entry_diagnostics


async def test_integration_setup_update_and_unload(hass, freezer):
    """Register real entities, discover updates and remove every listener on unload."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Beszel",
        data={
            "host": "http://beszel.local",
            "password": "password",
            "username": "user",
        },
        version=3,
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    prefix = f"beszel_{entry.entry_id}_system"
    with (
        patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class,
        patch(
            "homeassistant.helpers.entity.Entity.entity_registry_enabled_default",
            new_callable=PropertyMock,
            return_value=True,
        ),
    ):
        api = api_class.return_value
        api.host = "http://beszel.local"
        api.async_get_containers.return_value = [
            {
                "id": "c1",
                "system": "system",
                "cpu": 1,
                "updated": dt_util.utcnow().timestamp() * 1000,
            }
        ]
        api.async_get_network_monitors.return_value = []
        api.async_get_smart_devices.return_value = []
        api.async_get_systems = AsyncMock(
            return_value=[
                {
                    "id": "system",
                    "name": "Server",
                    "status": "up",
                    "info": {
                        "dt": 42.5,
                        "pu": [8, 2],
                        "sv": [60, 1],
                        "u": 90,
                        "v": "0.18.0",
                    },
                }
            ]
        )
        api.async_get_system_details = AsyncMock(return_value={"system": {"os": 0}})
        api.async_get_latest_system_stats = AsyncMock(
            return_value={
                "system": {
                    "created": dt_util.utcnow().isoformat(),
                    "stats": {
                        "bat": [80, 3],
                        "cpu": 12.5,
                        "efs": {"data": {"d": 100}},
                        "g": {"0": {"n": "Graphics", "u": 25}},
                        "t": {"cpu": 45, "cpu_thermal": 46},
                    },
                }
            }
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data
        assert entry.version == 4
        assert entry.options == {CONF_CONTAINERS: True, CONF_NETWORK_PROBES: True}

        def state(suffix, platform="sensor"):
            entity_id = registry.async_get_entity_id(
                platform, DOMAIN, f"{prefix}_{suffix}"
            )
            assert entity_id is not None
            return hass.states.get(entity_id)

        assert state("stats_cpu").state == "12.5"
        assert state("stats_cpu").attributes["unit_of_measurement"] == "%"
        assert state("temperature_cpu").state == "45.0"
        assert state("temperature_cpu").attributes["device_class"] == "temperature"
        assert state("temperature_cpu_thermal").state == "46.0"
        assert state("stats_battery_state").state == "charging"
        assert state("stats_efs_data_d").state == "107.3741824"
        assert state("stats_g_0_u").state == "25.0"
        assert state("info_os").state == "Linux"
        assert state("info_u").state == "90"
        assert state("info_v").state == "0.18.0"
        assert state("info_dt").state == "42.5"
        assert state("info_dt").attributes["device_class"] == "temperature"
        for suffix, expected in (
            ("services", "60"),
            ("failed_services", "1"),
            ("package_updates", "8"),
            ("security_updates", "2"),
        ):
            assert state(f"info_{suffix}").state == expected
            assert registry.async_get(
                state(f"info_{suffix}").entity_id
            ).entity_category == (EntityCategory.DIAGNOSTIC)
        assert state("container_c1_cpu").state == "1.0"
        assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == 18
        assert state("info_os").attributes.get("icon") == "mdi:linux"
        assert registry.async_get(state("info_os").entity_id).entity_category == (
            EntityCategory.DIAGNOSTIC
        )
        assert "state_class" not in state("info_u").attributes
        assert "state_class" not in state("stats_efs_data_d").attributes
        assert registry.async_get(
            state("stats_efs_data_d").entity_id
        ).entity_category == (EntityCategory.DIAGNOSTIC)

        diagnostics = await async_get_config_entry_diagnostics(hass, entry)
        assert diagnostics["config_entry"]["data"] == {
            "host": "**REDACTED**",
            "password": "**REDACTED**",
            "username": "**REDACTED**",
        }
        assert diagnostics["systems"]["system"]["stats"]["cpu"] == 12.5

        api.async_get_systems.return_value[0]["info"] = {}
        api.async_get_system_details.return_value = {}
        disk = {
            "cycles": 0,
            "hours": 120,
            "id": "disk",
            "name": "nvme0",
            "serial": "test-serial",
            "state": "PASSED",
            "system": "system",
            "temp": 37,
        }
        api.async_get_smart_devices.return_value = [disk]
        api.async_get_latest_system_stats.return_value = {
            "system": {
                "stats": {"b": [None, 1572864], "la": [0, 0.3, 0.15], "t": {"cpu": 47}},
                "created": dt_util.utcnow().isoformat(),
            }
        }
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert state("stats_nr").state == "1.572864"
        diagnostics = await async_get_config_entry_diagnostics(hass, entry)
        assert diagnostics["systems"]["system"]["smart_devices"]["disk"]["serial"] == (
            "**REDACTED**"
        )
        for minutes, expected in ((1, "0.0"), (5, "0.3"), (15, "0.15")):
            load = state(f"stats_load_average_{minutes}m")
            assert load.state == expected
            assert load.attributes["state_class"] == "measurement"
            assert "unit_of_measurement" not in load.attributes
        assert state("smart_disk_state", "binary_sensor").state == "off"
        assert state("smart_disk_state", "binary_sensor").attributes[
            "device_class"
        ] == ("problem")
        assert state("smart_disk_temp").state == "37.0"
        assert state("smart_disk_hours").state == "120.0"
        assert state("smart_disk_cycles").state == "0.0"
        assert state("temperature_cpu").state == "47.0"
        assert state("stats_cpu").state == "unknown"
        assert state("info_os").state == "unknown"
        for suffix in (
            "dt",
            "services",
            "failed_services",
            "package_updates",
            "security_updates",
        ):
            assert state(f"info_{suffix}").state == "unknown"
        assert coordinator._listeners

        device_registry = dr.async_get(hass)
        reported = device_registry.async_get_device_by_identifier(
            (DOMAIN, f"{entry.entry_id}_system"), entry.entry_id
        )
        removed = device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, f"{entry.entry_id}_removed")},
        )
        container = device_registry.async_get_device_by_identifier(
            (DOMAIN, f"{entry.entry_id}_system_container_c1"), entry.entry_id
        )
        assert container.via_device_id == reported.id
        assert not await async_remove_config_entry_device(hass, entry, reported)
        assert not await async_remove_config_entry_device(hass, entry, container)
        assert await async_remove_config_entry_device(hass, entry, removed)

        api.async_get_latest_system_stats.side_effect = RuntimeError("stats failed")
        disk["state"] = "FAILED"
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert state("stats_nr").state == "1.572864"
        assert state("smart_disk_state", "binary_sensor").state == "on"
        cached = coordinator.data["system"]["stats"]
        freezer.tick(301)
        api.async_get_smart_devices.side_effect = RuntimeError("S.M.A.R.T. failed")
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert state("stats_nr").state == "unavailable"
        assert state("stats_load_average_1m").state == "unavailable"
        assert state("smart_disk_state", "binary_sensor").state == "on"
        assert coordinator.data["system"]["stats"] == cached
        assert state("info_u").state == "unknown"
        assert state("status_status").state == "up"

        api.async_get_systems.return_value[0]["status"] = "down"
        api.async_get_smart_devices.side_effect = None
        disk["state"] = "UNKNOWN"
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert state("stats_nr").state == "unavailable"
        assert state("status_status").state == "down"
        assert state("smart_disk_state", "binary_sensor").state == "unknown"

        api.async_get_smart_devices.return_value = []
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert state("smart_disk_state", "binary_sensor").state == "unavailable"

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert not coordinator._listeners
        assert state("stats_cpu").state == "unavailable"


async def test_new_entries_enable_only_core_entities(hass):
    """New entries skip optional collections and enable only core system entities."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "http://beszel.local", "password": "password", "username": "u"},
        version=4,
    )
    entry.add_to_hass(hass)
    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.async_get_smart_devices.return_value = [
            {"hours": 1, "id": "disk", "state": "PASSED", "system": "system"}
        ]
        api.async_get_system_details.return_value = {}
        api.async_get_systems.return_value = [
            {"id": "system", "info": {"os": 0, "u": 90, "v": "0.18.0"}, "status": "up"}
        ]
        api.async_get_latest_system_stats.return_value = {
            "system": {
                "created": dt_util.utcnow().isoformat(),
                "stats": {"cpu": 1, "d": 100, "dp": 2, "mp": 3, "t": {"cpu": 40}},
            }
        }
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    registry = er.async_get(hass)
    prefix = f"beszel_{entry.entry_id}_system_"
    enabled = {
        registry_entry.unique_id.removeprefix(prefix): not registry_entry.disabled
        for registry_entry in er.async_entries_for_config_entry(
            registry, entry.entry_id
        )
    }
    assert enabled == {
        "info_os": True,
        "info_u": True,
        "info_v": True,
        "smart_disk_hours": False,
        "smart_disk_state": True,
        "stats_cpu": True,
        "stats_d": False,
        "stats_dp": True,
        "stats_mp": True,
        "status_status": True,
        "temperature_cpu": False,
    }
    api.async_get_containers.assert_not_called()
    api.async_get_network_monitors.assert_not_called()


async def test_probe_device_is_discovered_updated_and_removable(hass, freezer):
    """Discover probes on later refreshes and maintain the shared device lifecycle."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Beszel",
        data={
            "host": "http://beszel.local",
            "password": "password",
            "username": "user",
        },
        version=3,
    )
    entry.add_to_hass(hass)
    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    identifier = (DOMAIN, f"{entry.entry_id}_network_probes")
    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.host = "http://beszel.local"
        api.async_get_systems.return_value = [
            {"id": system, "name": system, "status": "up"} for system in ("one", "two")
        ]
        api.async_get_system_details.return_value = {}
        api.async_get_latest_system_stats.return_value = {}
        api.async_get_containers.return_value = []
        api.async_get_network_monitors.return_value = []
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data
        assert (
            devices.async_get_device_by_identifier(identifier, entry.entry_id) is None
        )

        api.async_get_network_monitors.return_value = [
            {
                "id": system,
                "system": system,
                "target": "example.com",
                "protocol": "icmp",
                "enabled": True,
                "interval": 30,
            }
            for system in ("one", "two")
        ]
        sample = {
            "created": int(dt_util.utcnow().timestamp() * 1000),
            "total_count": 2,
            "success_count": 1,
            "res_sum": 12000,
            "res_min": 12000,
            "res_max": 12000,
        }
        api.async_get_latest_network_monitor_stats.return_value = {
            "one": sample,
            "two": sample,
        }
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        device = devices.async_get_device_by_identifier(identifier, entry.entry_id)
        assert device is not None
        assert device.name == "Network Probes"
        probes = [
            entity
            for entity in er.async_entries_for_config_entry(entities, entry.entry_id)
            if entity.device_id == device.id
        ]
        assert len(probes) == 8
        assert not await async_remove_config_entry_device(hass, entry, device)
        entity_id = entities.async_get_entity_id(
            "sensor", DOMAIN, f"beszel_{entry.entry_id}_one_probe_one_response_time"
        )
        assert hass.states.get(entity_id).state == "12.0"
        assert "one example.com (ICMP)" in hass.states.get(entity_id).name

        monitor = api.async_get_network_monitors.return_value[0]
        monitor.update(target="new.example.com", protocol="tcp", port=443)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        state = hass.states.get(entity_id)
        assert "one new.example.com:443 (TCP)" in state.name
        assert state.attributes["target"] == "new.example.com"
        assert state.attributes["protocol"] == "tcp"
        api.async_get_systems.return_value[0]["name"] = "renamed"
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert "renamed new.example.com:443 (TCP)" in hass.states.get(entity_id).name
        entities.async_update_entity(entity_id, name="My Probe")

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data
        assert entities.async_get(entity_id).name == "My Probe"
        assert (
            "new.example.com:443 (TCP)" in entities.async_get(entity_id).original_name
        )

        api.async_get_latest_network_monitor_stats.side_effect = RuntimeError(
            "probe failed"
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == "12.0"
        freezer.tick(301)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == "unavailable"
        assert len(er.async_entries_for_device(entities, device.id)) == 8

        api.async_get_network_monitors.return_value = []
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert (
            "renamed new.example.com:443 (TCP)"
            in entities.async_get(entity_id).original_name
        )
        assert await async_remove_config_entry_device(hass, entry, device)
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert not coordinator._listeners


async def test_missing_hardware_readings_keep_registry_entries(hass):
    """Keep hardware registry entries while discovering new measurements."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Beszel",
        data={
            "host": "http://beszel.local",
            "password": "password",
            "username": "user",
        },
        version=3,
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    prefix = f"beszel_{entry.entry_id}_system"

    def stats(gpu_key, suffix):
        return {
            "system": {
                "created": dt_util.utcnow().isoformat(),
                "stats": {
                    "g": {
                        gpu_key: {"n": f"GPU {gpu_key}", "u": 1},
                        "x": {"n": "GPU x", "u": 1},
                    },
                    "t": {
                        "acpitz": 40,
                        "edge": 50,
                        f"edge_{suffix}": 51,
                        f"GPU {gpu_key}": 52,
                    },
                },
            }
        }

    def unique_ids():
        return {
            entity.unique_id.removeprefix(f"{prefix}_")
            for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
            if "_g_" in entity.unique_id or "temperature_" in entity.unique_id
        }

    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.host = "http://beszel.local"
        api.async_get_containers.return_value = []
        api.async_get_network_monitors.return_value = []
        api.async_get_systems.return_value = [
            {"id": "system", "name": "Server", "status": "up"}
        ]
        api.async_get_system_details.return_value = {}
        api.async_get_latest_system_stats.return_value = stats("1", 7)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data
        assert unique_ids() == {
            "stats_g_1_u",
            "stats_g_x_u",
            "temperature_GPU 1",
            "temperature_acpitz",
            "temperature_edge",
            "temperature_edge_7",
        }

        gpu_entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{prefix}_stats_g_1_u"
        )
        registry.async_update_entity(gpu_entity_id, name="Main GPU")
        original_gpu = registry.async_get(gpu_entity_id)
        initial = unique_ids()

        partial = stats("1", 7)
        del partial["system"]["stats"]["g"]["1"]
        del partial["system"]["stats"]["t"]["edge_7"]
        api.async_get_latest_system_stats.return_value = partial
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert unique_ids() == initial
        assert registry.async_get(gpu_entity_id) == original_gpu

        api.async_get_latest_system_stats.return_value = stats("2", 9)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert unique_ids() == initial | {
            "stats_g_2_u",
            "temperature_GPU 2",
            "temperature_edge_9",
        }
        assert registry.async_get(gpu_entity_id) == original_gpu
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_disk_entities_keep_automatic_entity_ids(hass):
    """Disks named by model and serial rename only IDs that were still automatic."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "http://beszel.local", "password": "password", "username": "u"},
        version=4,
    )
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"{entry.entry_id}_system")},
        name="Server",
    )
    registry = er.async_get(hass)
    prefix = f"beszel_{entry.entry_id}_system_smart"
    for disk_id in ("automatic", "custom"):
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{prefix}_{disk_id}_temp",
            config_entry=entry,
            device_id=device.id,
            has_entity_name=True,
            object_id_base=f"/dev/{disk_id} Temperature",
        )
    registry.async_update_entity(
        "sensor.server_dev_custom_temperature", new_entity_id="sensor.my_disk"
    )
    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.async_get_smart_devices.return_value = [
            {
                "id": disk_id,
                "model": "WD40",
                "serial": serial,
                "system": "system",
                "temp": 30,
            }
            for disk_id, serial in (("automatic", "S1234"), ("custom", "S5678"))
        ]
        api.async_get_system_details.return_value = {}
        api.async_get_systems.return_value = [{"id": "system", "name": "Server"}]
        api.async_get_latest_system_stats.return_value = {}
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        entity_id = "sensor.server_wd40_1234_temperature"
        problem_id = registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{prefix}_automatic_state"
        )
        disks = api.async_get_smart_devices.return_value
        disks[0]["model"] = "WD80"
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert "WD80 1234 Temperature" in hass.states.get(entity_id).name
        assert "WD80 1234" in hass.states.get(problem_id).name

        api.async_get_smart_devices.return_value = disks[1:]
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(entity_id).state == "unavailable"
        assert "WD80 1234 Temperature" in hass.states.get(entity_id).name
        api.async_get_smart_devices.return_value = disks
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    assert registry.async_get_entity_id(
        "sensor", DOMAIN, f"{prefix}_automatic_temp"
    ) == ("sensor.server_wd40_1234_temperature")
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{prefix}_custom_temp") == (
        "sensor.my_disk"
    )
    assert hass.states.get("sensor.server_wd40_1234_temperature").state == "30.0"


async def test_stale_unnamed_gpu_entities_are_removed_on_setup(hass):
    """Entities stranded by changing GPU keys go; customised and valid ones stay."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "http://beszel.local", "password": "password", "username": "u"},
        version=4,
    )
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"{entry.entry_id}_system")},
        name="Server",
    )
    registry = er.async_get(hass)
    prefix = f"beszel_{entry.entry_id}_system"

    def register(suffix, name):
        return registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{prefix}_{suffix}",
            config_entry=entry,
            device_id=device.id,
            has_entity_name=True,
            object_id_base=name,
            original_name=name,
        ).entity_id

    stale = [
        register("stats_g_12545_u", "N/A Usage"),
        register("stats_g_12798_mt", "N/A 12798 Memory Total"),
        register("stats_g_12798_u", "N/A 12798 Usage"),
        register("temperature_N/A", "Temperature N/A"),
        register("temperature_N/A 12798", "Temperature N/A 12798"),
    ]
    renamed = register("stats_g_19765_u", "N/A 19765 Usage")
    registry.async_update_entity(renamed, name="Desk GPU Usage")
    moved = register("temperature_N/A 19765", "Temperature N/A 19765")
    registry.async_update_entity(moved, new_entity_id="sensor.desk_gpu_temperature")
    kept = [
        renamed,
        "sensor.desk_gpu_temperature",
        register("stats_g_0_u", "NVIDIA RTX 4090 Usage"),
        register("stats_g_1_u", "1 Usage"),
        register("stats_g_card0_u", "AMD Radeon AI PRO R9700 Usage"),
        register("stats_efs_12798_u", "N/A 12798 Usage"),
        register("temperature_amdgpu_edge", "Temperature AMDGPU Edge"),
    ]

    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.host = "http://beszel.local"
        api.async_get_containers.return_value = []
        api.async_get_network_monitors.return_value = []
        api.async_get_smart_devices.return_value = []
        api.async_get_system_details.return_value = {}
        api.async_get_systems.return_value = [
            {"id": "system", "name": "Server", "status": "up"}
        ]
        api.async_get_latest_system_stats.return_value = {
            "system": {
                "created": dt_util.utcnow().isoformat(),
                "stats": {
                    "g": {
                        "30001": {"n": "N/A 30001", "mt": 1024, "u": 1},
                        "40002": {"n": "N/A 40002", "mt": 16368, "u": 2},
                    },
                    "t": {"N/A 30001": 46, "N/A 40002": 44},
                },
            }
        }
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert [entity_id for entity_id in stale if registry.async_get(entity_id)] == []
    assert [entity_id for entity_id in kept if not registry.async_get(entity_id)] == []
    assert {
        entity.entity_id: entity.unique_id.removeprefix(f"{prefix}_")
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if "placeholder" in entity.unique_id
    } == {
        "sensor.server_gpu_1_memory_total": "stats_g_placeholder_1_mt",
        "sensor.server_gpu_1_usage": "stats_g_placeholder_1_u",
        "sensor.server_gpu_2_memory_total": "stats_g_placeholder_2_mt",
        "sensor.server_gpu_2_usage": "stats_g_placeholder_2_u",
        "sensor.server_temperature_gpu_1": "temperature_placeholder_gpu_1",
        "sensor.server_temperature_gpu_2": "temperature_placeholder_gpu_2",
    }


@pytest.mark.parametrize(
    ("method", "behaviour", "expected"),
    [
        (
            "async_get_systems",
            {"side_effect": BeszelApiAuthError("rejected")},
            "Authentication failed for Beszel Hub http://beszel.local: rejected",
        ),
        (
            "async_get_system_details",
            {"side_effect": BeszelApiAuthError("rejected")},
            (
                "Authentication failed for Beszel Hub http://beszel.local"
                " for systems Server (system): rejected"
            ),
        ),
        (
            "async_get_systems",
            {"side_effect": RuntimeError("offline")},
            "Error communicating with Beszel Hub http://beszel.local: offline",
        ),
        (
            "async_get_smart_devices",
            {"return_value": [{"id": "disk"}]},
            (
                "Error communicating with Beszel Hub http://beszel.local"
                " for systems Server (system): 'system'"
            ),
        ),
    ],
)
async def test_setup_errors_render_translated_messages(
    hass, method, behaviour, expected
):
    """Setup failures name the Hub and any systems discovered before the error."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "http://beszel.local", "password": "password", "username": "u"},
        version=4,
    )
    entry.add_to_hass(hass)
    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.host = "http://beszel.local"
        api.async_get_systems.return_value = [{"id": "system", "name": "Server"}]
        api.async_get_system_details.return_value = {}
        api.async_get_smart_devices.return_value = []
        api.async_get_latest_system_stats.return_value = {}
        getattr(api, method).configure_mock(**behaviour)
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.reason == expected


async def test_diagnostics_handles_unloaded_entry(hass):
    """Diagnostics returns redacted config without crashing when setup failed."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "host": "http://beszel.local",
            "password": "password",
            "username": "user",
        },
        options={CONF_CONTAINERS: False},
    )
    entry.add_to_hass(hass)

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics == {
        "config_entry": {
            "data": {
                "host": "**REDACTED**",
                "password": "**REDACTED**",
                "username": "**REDACTED**",
            },
            "options": {CONF_CONTAINERS: False},
        },
        "systems": None,
    }


async def test_device_can_be_removed_from_unloaded_entry(hass):
    """Home Assistant can remove a device when setup failed or was disabled."""
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"{entry.entry_id}_system")},
    )

    assert await async_remove_config_entry_device(hass, entry, device)


async def test_entity_identities_never_change(hass):
    """Every platform keeps its exact unique IDs, translation keys and devices."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "http://beszel.local", "password": "password", "username": "u"},
        entry_id="hub",
        options={CONF_CONTAINERS: True, CONF_NETWORK_PROBES: True},
        version=4,
    )
    entry.add_to_hass(hass)
    disk_activity = [1, 2, 3, 4, 5, 6]
    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.host = "http://beszel.local"
        api.async_get_containers.return_value = [
            {
                "id": "c1",
                "system": "system",
                "cpu": 1,
                "health": 2,
                "memory": 3,
                "net": 4,
                "updated": 5,
            }
        ]
        api.async_get_network_monitors.return_value = [{"id": "m1", "system": "system"}]
        api.async_get_latest_network_monitor_stats.return_value = {
            "m1": {
                "total_count": 1,
                "success_count": 1,
                "res_sum": 1,
                "res_min": 1,
                "res_max": 1,
            }
        }
        api.async_get_smart_devices.return_value = [
            {
                "attributes": [{"n": "PercentageUsed", "rv": 5}],
                "cycles": 1,
                "hours": 2,
                "id": "d1",
                "system": "system",
                "temp": 30,
            }
        ]
        api.async_get_system_details.return_value = {
            "system": {"cores": 4, "cpu": "CPU", "kernel": "6.1", "os": 0}
        }
        api.async_get_systems.return_value = [
            {
                "id": "system",
                "info": {"dt": 1, "pu": [2, 1], "sv": [9, 1], "t": 8, "u": 1, "v": "1"},
            }
        ]
        api.async_get_latest_system_stats.return_value = {
            "system": {
                "stats": {
                    **dict.fromkeys(("cpu", "d", "dp", "du", "m", "mb", "mp"), 1),
                    **dict.fromkeys(("mu", "mz", "s", "su"), 1),
                    "b": [1, 2],
                    "bat": [80, 3],
                    "dio": [1, 2],
                    "dios": disk_activity,
                    "efs": {
                        "fs": {"d": 9, "dios": disk_activity, "du": 3, "rb": 1, "wb": 1}
                    },
                    "g": {"0": {"mt": 9, "mu": 3, "p": 5, "pp": 6, "u": 7}},
                    "la": [1, 2, 3],
                    "t": {"cpu_thermal": 40, "nvme": 30},
                }
            }
        }
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    devices = dr.async_get(hass)
    identities: dict[str, dict[str, str]] = {}
    for entity in er.async_entries_for_config_entry(er.async_get(hass), "hub"):
        ((_, device),) = devices.async_get(entity.device_id).identifiers
        identities.setdefault(f"{entity.domain} {device}", {})[
            entity.unique_id.removeprefix("beszel_hub_system_")
        ] = entity.translation_key
    assert identities == {
        "binary_sensor hub_system": {
            "smart_d1_state": "smart_problem",
        },
        "sensor hub_network_probes": {
            "probe_m1_packet_loss": "probe_packet_loss",
            "probe_m1_res_max": "probe_max_response_time",
            "probe_m1_res_min": "probe_min_response_time",
            "probe_m1_response_time": "probe_response_time",
        },
        "sensor hub_system": {
            "info_c": "cpu_cores",
            "info_dt": "dashboard_temperature",
            "info_failed_services": "failed_services",
            "info_k": "kernel_version",
            "info_m": "cpu_model",
            "info_os": "operating_system",
            "info_package_updates": "package_updates",
            "info_security_updates": "security_updates",
            "info_services": "services",
            "info_t": "cpu_threads",
            "info_u": "uptime",
            "info_v": "agent_version",
            "smart_d1_cycles": "smart_power_cycles",
            "smart_d1_hours": "smart_power_on_hours",
            "smart_d1_temp": "smart_temperature",
            "smart_d1_wear": "smart_wear",
            "stats_battery_percent": "battery_level",
            "stats_battery_state": "battery_state",
            "stats_cpu": "cpu_usage",
            "stats_d": "disk_total",
            "stats_disk_io_utilisation_percent": "disk_io_utilisation",
            "stats_disk_read_await_ms": "disk_read_await",
            "stats_disk_read_time_percent": "disk_read_time",
            "stats_disk_weighted_io_percent": "disk_weighted_io",
            "stats_disk_write_await_ms": "disk_write_await",
            "stats_disk_write_time_percent": "disk_write_time",
            "stats_dp": "disk_usage",
            "stats_dr": "disk_read_speed",
            "stats_du": "disk_used",
            "stats_dw": "disk_write_speed",
            "stats_efs_fs_d": "filesystem_total",
            "stats_efs_fs_dp": "filesystem_usage",
            "stats_efs_fs_du": "filesystem_used",
            "stats_efs_fs_io_utilisation_percent": "filesystem_io_utilisation",
            "stats_efs_fs_r": "filesystem_read_speed",
            "stats_efs_fs_read_await_ms": "filesystem_read_await",
            "stats_efs_fs_read_time_percent": "filesystem_read_time",
            "stats_efs_fs_w": "filesystem_write_speed",
            "stats_efs_fs_weighted_io_percent": "filesystem_weighted_io",
            "stats_efs_fs_write_await_ms": "filesystem_write_await",
            "stats_efs_fs_write_time_percent": "filesystem_write_time",
            "stats_g_0_mt": "gpu_memory_total",
            "stats_g_0_mu": "gpu_memory_used",
            "stats_g_0_p": "gpu_power_draw",
            "stats_g_0_pp": "gpu_package_power",
            "stats_g_0_u": "gpu_usage",
            "stats_load_average_15m": "load_average_15m",
            "stats_load_average_1m": "load_average_1m",
            "stats_load_average_5m": "load_average_5m",
            "stats_m": "memory_total",
            "stats_mb": "memory_buffer_cache",
            "stats_mp": "memory_usage",
            "stats_mu": "memory_used",
            "stats_mz": "memory_zfs_arc",
            "stats_nr": "network_received_speed",
            "stats_ns": "network_sent_speed",
            "stats_s": "swap_total",
            "stats_sp": "swap_usage",
            "stats_su": "swap_used",
            "status_status": "status",
            "temperature_cpu_thermal": "cpu_temperature",
            "temperature_nvme": "temperature",
        },
        "sensor hub_system_container_c1": {
            "container_c1_cpu": "container_cpu_usage",
            "container_c1_health": "container_health",
            "container_c1_memory": "container_memory_used",
            "container_c1_net": "container_network_speed",
            "container_c1_updated": "container_last_report",
        },
    }


async def test_returning_container_is_rediscovered_after_device_removal(hass):
    """A container that starts again gets its device back without a reload."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "http://beszel.local", "password": "password", "username": "u"},
        options={CONF_CONTAINERS: True},
        version=4,
    )
    entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    identifier = (DOMAIN, f"{entry.entry_id}_system_container_c1")
    container = {"id": "c1", "system": "system", "cpu": 1}
    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.async_get_containers.return_value = [container]
        api.async_get_latest_system_stats.return_value = {}
        api.async_get_smart_devices.return_value = []
        api.async_get_system_details.return_value = {}
        api.async_get_systems.return_value = [{"id": "system", "status": "up"}]
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        api.async_get_containers.return_value = []
        await entry.runtime_data.async_refresh()
        device = devices.async_get_device_by_identifier(identifier, entry.entry_id)
        assert await async_remove_config_entry_device(hass, entry, device)
        devices.async_remove_device(device.id)
        await hass.async_block_till_done()

        api.async_get_containers.return_value = [container]
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert devices.async_get_device_by_identifier(identifier, entry.entry_id)
    assert er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"beszel_{entry.entry_id}_system_container_c1_cpu"
    )
