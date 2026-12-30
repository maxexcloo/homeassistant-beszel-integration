"""DataUpdateCoordinator for the Beszel integration."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from functools import partial
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import BeszelApiAuthError, BeszelApiClient
from .const import (
    ATTR_CORES,
    ATTR_CPU_MODEL,
    ATTR_KERNEL_VERSION,
    ATTR_OS,
    CONF_CONTAINERS,
    CONF_NETWORK_PROBES,
    CONF_UPDATE_INTERVAL,
    DEFAULT_CONTAINERS,
    DEFAULT_NETWORK_PROBES,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    STATS_MAX_AGE,
)
from .data import probe_max_age

_LOGGER = logging.getLogger(__name__)

type BeszelConfigEntry = ConfigEntry[BeszelDataUpdateCoordinator]

# Beszel system_details fields mapped onto the info keys used in entity IDs.
_DETAILS_TO_INFO = {
    "cores": ATTR_CORES,
    "cpu": ATTR_CPU_MODEL,
    "kernel": ATTR_KERNEL_VERSION,
    "os": ATTR_OS,
}


def _system_names(systems: list[dict[str, Any]]) -> str:
    """Describe systems by name and ID for log messages."""
    return ", ".join(
        f"{system.get('name', system['id'])} ({system['id']})" for system in systems
    )


def _merge_system_info(
    info: dict[str, Any] | None, details: dict[str, Any]
) -> dict[str, Any] | None:
    """Merge static Beszel details into a system info mapping."""
    merged = {
        **(info or {}),
        **{
            info_key: details[detail_key]
            for detail_key, info_key in _DETAILS_TO_INFO.items()
            if details.get(detail_key) not in (None, "")
        },
    }
    return merged or None


class BeszelDataUpdateCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Manages fetching data from the Beszel API."""

    config_entry: BeszelConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        api_client: BeszelApiClient,
        config_entry: BeszelConfigEntry,
    ) -> None:
        """Initialise the data update coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(
                minutes=config_entry.options.get(
                    CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
                )
            ),
        )
        self._details: dict[str, dict[str, Any]] = {}
        self.api_client = api_client

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        """Fetch data from API endpoint."""
        names = ""
        try:
            systems = await self.api_client.async_get_systems()
            if not systems:
                _LOGGER.info("No systems found on Beszel Hub %s", self.api_client.host)
                return {}

            names = _system_names(systems)
            containers, details, probes, smart_devices, records = await asyncio.gather(
                self._fetch_containers(systems),
                self._fetch_system_details(systems),
                self._fetch_network_probes(systems),
                self._fetch_grouped_records(
                    systems,
                    self.api_client.async_get_smart_devices,
                    "smart_devices",
                    "S.M.A.R.T. reports",
                ),
                self._fetch_optional(
                    systems,
                    partial(
                        self.api_client.async_get_latest_system_stats,
                        dt_util.utcnow() - STATS_MAX_AGE,
                    ),
                    "statistics",
                ),
            )

            stats_created_key = "created"
            if records is None:
                records = self.data or {}
                stats_created_key = "stats_created"

            all_system_data = {}
            for system in systems:
                system_id = system["id"]
                record = records.get(system_id, {})
                all_system_data[system_id] = {
                    "containers": containers.get(system_id, {}),
                    "info": _merge_system_info(
                        system.get("info"), details.get(system_id, {})
                    ),
                    "name": system.get("name", system_id),
                    "network_probes": probes.get(system_id, {}),
                    "smart_devices": smart_devices.get(system_id, {}),
                    "stats": record.get("stats"),
                    "stats_created": record.get(stats_created_key),
                    "status": system.get("status", "unknown"),
                }

            return all_system_data

        except BeszelApiAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="invalid_auth_systems" if names else "invalid_auth",
                translation_placeholders=self._error_placeholders(names, err),
            ) from err
        except Exception as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed_systems" if names else "update_failed",
                translation_placeholders=self._error_placeholders(names, err),
            ) from err

    def _error_placeholders(self, names: str, err: Exception) -> dict[str, str]:
        """Identify the Hub and any systems already discovered in an error message."""
        return {
            "error": str(err),
            "host": self.api_client.host,
            "systems": names,
        }

    async def _fetch_containers(
        self, systems: list[dict[str, Any]]
    ) -> dict[str, dict[str, dict[str, Any]]]:
        """Fetch container reports, reusing the cached reports on failure."""
        if not self.config_entry.options.get(CONF_CONTAINERS, DEFAULT_CONTAINERS):
            return {}
        return await self._fetch_grouped_records(
            systems, self.api_client.async_get_containers, "containers", "containers"
        )

    async def _fetch_network_probes(
        self, systems: list[dict[str, Any]]
    ) -> dict[str, dict[str, dict[str, Any]]]:
        """Fetch probes independently, preserving each failed sample's cache."""
        if not self.config_entry.options.get(
            CONF_NETWORK_PROBES, DEFAULT_NETWORK_PROBES
        ):
            return {}
        cached = {
            system["id"]: (self.data or {})
            .get(system["id"], {})
            .get("network_probes", {})
            for system in systems
        }
        monitors = await self._fetch_optional(
            systems, self.api_client.async_get_network_monitors, "network monitors"
        )
        if monitors is None:
            return cached

        monitors = [monitor for monitor in monitors if monitor.get("system") in cached]
        if not monitors:
            return {}
        # Older samples would be unavailable, so fetch only those still fresh enough.
        max_age = max(probe_max_age(monitor.get("interval")) for monitor in monitors)
        since = (dt_util.utcnow().timestamp() - max_age) * 1000
        records = await self._fetch_optional(
            systems,
            partial(self.api_client.async_get_latest_network_monitor_stats, since),
            "network probe statistics",
        )
        if records is None:
            records = {
                monitor["id"]: cached[monitor["system"]]
                .get(monitor["id"], {})
                .get("stats")
                for monitor in monitors
            }
        probes: dict[str, dict[str, dict[str, Any]]] = {}
        for monitor in monitors:
            probes.setdefault(monitor["system"], {})[monitor["id"]] = {
                **monitor,
                "stats": records.get(monitor["id"]),
            }
        return probes

    async def _fetch_system_details(
        self, systems: list[dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        """Fetch static system details, reusing the last details on failure."""
        details = await self._fetch_optional(
            systems, self.api_client.async_get_system_details, "system details"
        )
        if details is not None:
            self._details = details
        return self._details

    async def _fetch_grouped_records(
        self,
        systems: list[dict[str, Any]],
        fetch: Callable[[], Awaitable[list[dict[str, Any]]]],
        cache_key: str,
        label: str,
    ) -> dict[str, dict[str, dict[str, Any]]]:
        """Group optional records by system and keep the cache on request failure."""
        records = await self._fetch_optional(systems, fetch, label)
        if records is None:
            return {
                system_id: system.get(cache_key, {})
                for system_id, system in (self.data or {}).items()
            }
        grouped: dict[str, dict[str, dict[str, Any]]] = {}
        for record in records:
            grouped.setdefault(record["system"], {})[record["id"]] = record
        return grouped

    async def _fetch_optional[T](
        self,
        systems: list[dict[str, Any]],
        fetch: Callable[[], Awaitable[T]],
        label: str,
    ) -> T | None:
        """Return optional Hub data, or None after logging a non-auth failure."""
        try:
            return await fetch()
        except BeszelApiAuthError:
            raise
        except Exception as err:  # noqa: BLE001 - optional data keeps its cache
            _LOGGER.warning(
                "Error fetching %s from Beszel Hub %s for systems %s: %s",
                label,
                self.api_client.host,
                _system_names(systems),
                err,
            )
            return None
