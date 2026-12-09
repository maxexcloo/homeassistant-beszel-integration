"""Tests for the Beszel data coordinator."""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.beszel.api import BeszelApiAuthError
from custom_components.beszel.const import (
    CONF_CONTAINERS,
    CONF_NETWORK_PROBES,
    CONF_UPDATE_INTERVAL,
    DOMAIN,
    SUBENTRY_TYPE_SYSTEM,
)
from custom_components.beszel.coordinator import BeszelDataUpdateCoordinator


def entry_with_systems(*system_ids):
    """An entry whose system subentries enable containers and probes."""
    return MockConfigEntry(
        domain=DOMAIN,
        subentries_data=[
            {
                "subentry_type": SUBENTRY_TYPE_SYSTEM,
                "title": system_id,
                "data": {CONF_CONTAINERS: True, CONF_NETWORK_PROBES: True},
                "unique_id": system_id,
            }
            for system_id in system_ids
        ],
    )


class FakeApiClient:
    """Return deterministic Beszel data."""

    host = "http://beszel.local"

    async def async_get_latest_system_stats(self, since):
        """Return fresh stats for every system except the failed one."""
        record = {"stats": {"cpu": 12.5}, "created": dt_util.utcnow().isoformat()}
        return {"healthy": record, "system": record}

    async def async_get_containers(self):
        """Return no containers by default."""
        return []

    async def async_get_network_monitors(self):
        """Return no probes by default."""
        return []

    async def async_get_smart_devices(self):
        """Return no disk reports by default."""
        return []

    async def async_get_system_details(self):
        """Return no static system details by default."""
        return {}

    async def async_get_systems(self):
        """Return two systems."""
        return [
            {"id": "healthy", "name": "Healthy", "status": "up"},
            {"id": "failed", "name": "Failed", "status": "down"},
        ]


class TestBeszelDataUpdateCoordinator:
    """Exercise Beszel coordinator update behaviour."""

    async def test_update_interval_comes_from_entry_options(self, hass):
        """The shared coordinator polls at the Hub-wide entry interval."""
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=FakeApiClient(),
            config_entry=MockConfigEntry(
                domain=DOMAIN,
                options={CONF_UPDATE_INTERVAL: 7},
                subentries_data=[
                    {
                        "subentry_type": SUBENTRY_TYPE_SYSTEM,
                        "title": "one",
                        "data": {CONF_CONTAINERS: True, CONF_NETWORK_PROBES: True},
                        "unique_id": "one",
                    },
                    {
                        "subentry_type": SUBENTRY_TYPE_SYSTEM,
                        "title": "two",
                        "data": {CONF_CONTAINERS: True, CONF_NETWORK_PROBES: True},
                        "unique_id": "two",
                    },
                ],
            ),
        )
        assert coordinator.update_interval == timedelta(minutes=7)

        assert BeszelDataUpdateCoordinator(
            hass,
            api_client=FakeApiClient(),
            config_entry=MockConfigEntry(domain=DOMAIN),
        ).update_interval == timedelta(minutes=1)

    async def test_missing_subentries_warn_once_with_hub_and_system_names(
        self, hass, caplog
    ):
        """Hub systems without a subentry point to the add-system flow once each."""
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=FakeApiClient(),
            config_entry=entry_with_systems("unrelated"),
        )
        with caplog.at_level("WARNING", logger="custom_components.beszel.coordinator"):
            await coordinator.async_refresh()
            await coordinator.async_refresh()
        assert (
            "Beszel Hub http://beszel.local reports system Healthy (healthy) "
            "with no config subentry" in caplog.text
        )
        assert "Failed (failed)" in caplog.text
        assert caplog.text.count("with no config subentry") == 2
        assert coordinator.data == {}

    async def test_only_configured_systems_are_fetched(self, hass):
        """Optional Hub data is never fetched for systems without a subentry."""
        api = FakeApiClient()
        api.async_get_system_details = AsyncMock(return_value={})
        api.async_get_latest_system_stats = AsyncMock(return_value={})
        api.async_get_smart_devices = AsyncMock(return_value=[])
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=entry_with_systems("healthy"),
        )
        data = await coordinator._async_update_data()
        assert set(data) == {"healthy"}
        api.async_get_system_details.assert_awaited_once()
        api.async_get_latest_system_stats.assert_awaited_once()
        api.async_get_smart_devices.assert_awaited_once()

    async def test_probe_failures_preserve_cache_and_do_not_block_system_stats(
        self, hass, caplog
    ):
        """A failed probe query keeps cached samples while hosts still update."""
        api = FakeApiClient()
        api.async_get_network_monitors = AsyncMock(
            return_value=[
                {"id": "one", "system": "healthy", "enabled": True},
                {"id": "two", "system": "healthy", "enabled": True},
                {"id": "orphan", "system": "removed"},
            ]
        )
        api.async_get_latest_network_monitor_stats = AsyncMock(
            side_effect=RuntimeError("probe statistics unavailable")
        )
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=entry_with_systems("healthy"),
        )
        sample = {"created": 1000, "total_count": 1}
        coordinator.data = {
            "healthy": {
                "network_probes": {
                    "one": {"stats": sample},
                    "deleted": {"stats": sample},
                }
            }
        }
        data = await coordinator._async_update_data()
        probes = data["healthy"]["network_probes"]
        assert probes["one"]["stats"] == sample
        assert probes["two"]["stats"] is None
        assert set(probes) == {"one", "two"}
        assert data["healthy"]["stats"] == {"cpu": 12.5}
        assert api.async_get_latest_network_monitor_stats.await_count == 1
        assert any(
            "http://beszel.local" in message
            and "healthy" in message
            and "probe statistics" in message
            for message in caplog.messages
        )

        api.async_get_latest_network_monitor_stats.side_effect = None
        api.async_get_latest_network_monitor_stats.return_value = {
            "two": {"created": 1234, "total_count": 2}
        }
        fresh = (await coordinator._async_update_data())["healthy"]["network_probes"]
        assert fresh["one"]["stats"] is None
        assert fresh["two"]["stats"]["created"] == 1234

        coordinator.data = data
        api.async_get_network_monitors.side_effect = RuntimeError(
            "monitors unavailable"
        )
        assert (await coordinator._async_update_data())["healthy"][
            "network_probes"
        ] == probes
        api.async_get_network_monitors.side_effect = None
        api.async_get_network_monitors.return_value = []
        assert (await coordinator._async_update_data())["healthy"][
            "network_probes"
        ] == {}

    @pytest.mark.parametrize("endpoint", ["monitors", "stats"])
    async def test_probe_authentication_failures_start_reauthentication(
        self, hass, endpoint
    ):
        """Probe authentication failures must not be swallowed as partial outages."""
        api = FakeApiClient()
        api.async_get_network_monitors = AsyncMock(
            return_value=[{"id": "probe", "system": "healthy"}]
        )
        api.async_get_latest_network_monitor_stats = AsyncMock()
        method = (
            api.async_get_network_monitors
            if endpoint == "monitors"
            else api.async_get_latest_network_monitor_stats
        )
        method.side_effect = BeszelApiAuthError("expired token")
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=entry_with_systems("healthy"),
        )
        with pytest.raises(ConfigEntryAuthFailed, match=r"beszel\.local"):
            await coordinator._async_update_data()

    async def test_missing_probe_sample_does_not_reuse_old_measurement(self, hass):
        """An empty successful query differs from a request failure."""
        api = FakeApiClient()
        api.async_get_network_monitors = AsyncMock(
            return_value=[{"id": "probe", "system": "healthy"}]
        )
        api.async_get_latest_network_monitor_stats = AsyncMock(return_value={})
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=entry_with_systems("healthy"),
        )
        coordinator.data = {
            "healthy": {"network_probes": {"probe": {"stats": {"total_count": 5}}}}
        }
        data = await coordinator._async_update_data()
        assert data["healthy"]["network_probes"]["probe"]["stats"] is None

    async def test_details_failure_retains_cached_info_with_fresh_statistics(
        self, hass, caplog
    ):
        """A partial details outage must not clear static sensors."""

        class DetailsFailureApi(FakeApiClient):
            details_available = True

            async def async_get_systems(self):
                return [{"id": "system", "name": "Server", "status": "up"}]

            async def async_get_system_details(self):
                if not self.details_available:
                    raise RuntimeError("details unavailable")
                return {"system": {"cores": 4, "cpu": "CPU", "kernel": "k", "os": 0}}

        api = DetailsFailureApi()
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=entry_with_systems("system"),
        )
        info = (await coordinator._async_update_data())["system"]["info"]
        api.details_available = False
        with caplog.at_level("WARNING", logger="custom_components.beszel.coordinator"):
            data = await coordinator._async_update_data()
        assert data["system"]["info"] == info == {"c": 4, "k": "k", "m": "CPU", "os": 0}
        assert data["system"]["stats"] == {"cpu": 12.5}
        assert "details unavailable" in caplog.text

    async def test_statistics_failure_uses_cache(self, hass, caplog):
        """A failed statistics query keeps every system's cached record."""
        api = FakeApiClient()
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=entry_with_systems("healthy", "failed"),
        )
        data = await coordinator._async_update_data()
        assert data["healthy"]["stats"] == {"cpu": 12.5}
        assert data["failed"]["stats"] is None
        coordinator.data = data
        api.async_get_latest_system_stats = AsyncMock(
            side_effect=RuntimeError("stats unavailable")
        )
        with caplog.at_level("WARNING", logger="custom_components.beszel.coordinator"):
            cached = await coordinator._async_update_data()
        assert cached["healthy"]["stats"] == {"cpu": 12.5}
        assert cached["healthy"]["stats_created"] == data["healthy"]["stats_created"]
        assert cached["failed"]["status"] == "down"
        assert any(
            "http://beszel.local" in message and "Healthy (healthy)" in message
            for message in caplog.messages
        )

    async def test_statistics_authentication_failure_starts_reauthentication(
        self, hass
    ):
        """An authentication failure for one system is not treated as partial."""

        class AuthenticationFailureApi(FakeApiClient):
            async def async_get_latest_system_stats(self, since):
                raise BeszelApiAuthError("expired token")

            async def async_get_systems(self):
                return [{"id": "system", "name": "Server", "status": "up"}]

        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=AuthenticationFailureApi(),
            config_entry=entry_with_systems("system"),
        )
        with pytest.raises(
            ConfigEntryAuthFailed, match=r"beszel\.local for systems Server \(system\)"
        ):
            await coordinator._async_update_data()

    async def test_unexpected_update_failure_identifies_hub_and_systems(self, hass):
        """Include discovered systems when reporting an unexpected update failure."""
        api = FakeApiClient()
        api.async_get_containers = AsyncMock(return_value=[{"system": "healthy"}])
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=entry_with_systems("healthy"),
        )
        with pytest.raises(
            UpdateFailed, match=r"beszel\.local for systems Healthy \(healthy\)"
        ):
            await coordinator._async_update_data()

    async def test_missing_statistics_remain_unavailable(self, hass):
        """A missing latest record remains distinct from empty statistics."""

        class MissingStatisticsApi(FakeApiClient):
            async def async_get_latest_system_stats(self, since):
                return {}

            async def async_get_systems(self):
                return [{"id": "system", "name": "Server", "status": "up"}]

        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=MissingStatisticsApi(),
            config_entry=entry_with_systems("system"),
        )
        data = await coordinator._async_update_data()
        assert data["system"]["info"] is None
        assert data["system"]["stats"] is None

    async def test_system_details_merge_into_info(self, hass):
        """Static details populate the info mapping for newer hubs."""

        class DetailedApi(FakeApiClient):
            async def async_get_systems(self):
                return [{"id": "system", "name": "Server", "status": "up"}]

            async def async_get_system_details(self):
                return {
                    "system": {
                        "cores": 4,
                        "cpu": "ARM Cortex-A76",
                        "kernel": "6.1.0-rpi8",
                        "os": 0,
                    }
                }

        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=DetailedApi(),
            config_entry=entry_with_systems("system"),
        )
        data = await coordinator._async_update_data()
        assert data["system"]["info"]["c"] == 4
        assert data["system"]["info"]["m"] == "ARM Cortex-A76"
        assert data["system"]["info"]["k"] == "6.1.0-rpi8"
        assert data["system"]["info"]["os"] == 0

    async def test_containers_are_grouped_and_cached_on_failure(self, hass, caplog):
        """Containers map to their systems and keep their cache during outages."""
        api = FakeApiClient()
        container = {"id": "c1", "system": "healthy", "cpu": 1.5}
        api.async_get_network_monitors = AsyncMock(return_value=[])
        api.async_get_containers = AsyncMock(
            return_value=[container, {"id": "c2", "system": "removed"}]
        )
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=entry_with_systems("healthy"),
        )
        data = await coordinator._async_update_data()
        assert data["healthy"]["containers"] == {"c1": container}
        assert "failed" not in data

        coordinator.data = data
        api.async_get_containers.side_effect = RuntimeError("containers unavailable")
        cached = await coordinator._async_update_data()
        assert cached["healthy"]["containers"] == {"c1": container}
        assert cached["healthy"]["stats"] == {"cpu": 12.5}
        assert "containers unavailable" in caplog.text

        api.async_get_containers.side_effect = BeszelApiAuthError("expired token")
        with pytest.raises(ConfigEntryAuthFailed):
            await coordinator._async_update_data()

    async def test_disabled_containers_and_probes_are_not_fetched(self, hass):
        """Containers and probes are off by default and skip their collections."""
        api = FakeApiClient()
        api.async_get_network_monitors = AsyncMock(return_value=[])
        api.async_get_containers = AsyncMock(
            return_value=[{"id": "c1", "system": "healthy"}]
        )
        coordinator = BeszelDataUpdateCoordinator(
            hass,
            api_client=api,
            config_entry=MockConfigEntry(
                domain=DOMAIN,
                subentries_data=[
                    {
                        "subentry_type": SUBENTRY_TYPE_SYSTEM,
                        "title": "Healthy",
                        "data": {CONF_CONTAINERS: False, CONF_NETWORK_PROBES: False},
                        "unique_id": "healthy",
                    }
                ],
            ),
        )
        data = await coordinator._async_update_data()
        assert data["healthy"]["containers"] == {}
        assert data["healthy"]["network_probes"] == {}
        api.async_get_containers.assert_not_called()
        api.async_get_network_monitors.assert_not_called()
