"""DataUpdateCoordinator for the Beszel integration."""

import asyncio
import logging
from datetime import timedelta
from functools import partial

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import BeszelApiAuthError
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

# Beszel system_details fields mapped onto the info keys used in entity IDs.
_DETAILS_TO_INFO = {
    "cores": ATTR_CORES,
    "cpu": ATTR_CPU_MODEL,
    "kernel": ATTR_KERNEL_VERSION,
    "os": ATTR_OS,
}


def _system_names(systems):
    """Describe systems by name and ID for log messages."""
    return ", ".join(
        f"{system.get('name', system['id'])} ({system['id']})" for system in systems
    )


def _merge_system_info(info, details):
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


class BeszelDataUpdateCoordinator(DataUpdateCoordinator):
    """Manages fetching data from the Beszel API."""

    def __init__(self, hass, api_client, config_entry):
        """Initialise the data update coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(
                minutes=self._update_interval_minutes(config_entry)
            ),
        )
        self._details = {}
        self.api_client = api_client
        self._warned_missing_subentries = set()

    def _warn_about_missing_subentries(self, systems):
        """Point users to the add-system flow for Hub systems without a subentry."""
        configured = {
            subentry.unique_id for subentry in self.config_entry.subentries.values()
        }
        for system in systems:
            system_id = str(system["id"])
            if system_id in configured or system_id in self._warned_missing_subentries:
                continue
            self._warned_missing_subentries.add(system_id)
            _LOGGER.warning(
                "Beszel Hub %s reports system %s (%s) with no config subentry; "
                "add it via the Add System flow to monitor it",
                self.api_client.host,
                system.get("name", system_id),
                system_id,
            )

    @staticmethod
    def _update_interval_minutes(config_entry):
        """Use the Hub-wide polling interval stored on the entry."""
        return config_entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)

    def subentry_for_system(self, system_id):
        """Return the subentry a system belongs to, if any."""
        return next(
            (
                subentry
                for subentry in self.config_entry.subentries.values()
                if subentry.unique_id == str(system_id)
            ),
            None,
        )

    def subentry_id_for_system(self, system_id):
        """Return the subentry ID a system belongs to, if any."""
        subentry = self.subentry_for_system(system_id)
        return subentry.subentry_id if subentry is not None else None

    def _containers_enabled(self, system_id):
        """Containers follow the subentry switch, off when there is no subentry."""
        subentry = self.subentry_for_system(system_id)
        if subentry is None:
            return DEFAULT_CONTAINERS
        return bool(subentry.data.get(CONF_CONTAINERS, DEFAULT_CONTAINERS))

    def _network_probes_enabled(self, system_id):
        """Network probes follow the subentry switch, off when there is no subentry."""
        subentry = self.subentry_for_system(system_id)
        if subentry is None:
            return DEFAULT_NETWORK_PROBES
        return bool(subentry.data.get(CONF_NETWORK_PROBES, DEFAULT_NETWORK_PROBES))

    async def _async_update_data(self):
        """Fetch data from API endpoint."""
        scope = f"Beszel Hub {self.api_client.host}"
        try:
            systems = await self.api_client.async_get_systems()
            if not systems:
                _LOGGER.info("No systems found on Beszel Hub %s", self.api_client.host)
                return {}

            self._warn_about_missing_subentries(systems)
            configured = {
                str(subentry.unique_id)
                for subentry in self.config_entry.subentries.values()
            }
            monitored = [
                system for system in systems if str(system["id"]) in configured
            ]
            if not monitored:
                _LOGGER.info(
                    "No configured systems on Beszel Hub %s", self.api_client.host
                )
                return {}
            scope = f"{scope} for systems {_system_names(monitored)}"
            containers, details, probes, smart_devices, records = await asyncio.gather(
                self._fetch_containers(monitored),
                self._fetch_system_details(monitored),
                self._fetch_network_probes(monitored),
                self._fetch_grouped_records(
                    monitored,
                    self.api_client.async_get_smart_devices,
                    "smart_devices",
                    "S.M.A.R.T. reports",
                ),
                self._fetch_optional(
                    monitored,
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
            for system in monitored:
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
                f"Authentication failed for {scope}: {err}"
            ) from err
        except Exception as err:
            raise UpdateFailed(f"Error communicating with {scope}: {err}") from err

    async def _fetch_containers(self, systems):
        """Fetch container reports for systems with containers enabled."""
        enabled = [
            system for system in systems if self._containers_enabled(system["id"])
        ]
        if not enabled:
            return {}
        return await self._fetch_grouped_records(
            enabled, self.api_client.async_get_containers, "containers", "containers"
        )

    async def _fetch_network_probes(self, systems):
        """Fetch probes independently, preserving each failed sample's cache."""
        systems = [
            system for system in systems if self._network_probes_enabled(system["id"])
        ]
        if not systems:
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

        enabled_ids = {system["id"] for system in systems}
        monitors = [
            monitor for monitor in monitors if monitor.get("system") in enabled_ids
        ]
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
        probes = {}
        for monitor in monitors:
            probes.setdefault(monitor["system"], {})[monitor["id"]] = {
                **monitor,
                "stats": records.get(monitor["id"]),
            }
        return probes

    async def _fetch_system_details(self, systems):
        """Fetch static system details, reusing the last details on failure."""
        details = await self._fetch_optional(
            systems, self.api_client.async_get_system_details, "system details"
        )
        if details is not None:
            self._details = details
        return self._details

    async def _fetch_grouped_records(self, systems, fetch, cache_key, label):
        """Group optional records by system and keep the cache on request failure."""
        records = await self._fetch_optional(systems, fetch, label)
        if records is None:
            return {
                system_id: system.get(cache_key, {})
                for system_id, system in (self.data or {}).items()
            }
        grouped = {}
        for record in records:
            grouped.setdefault(record["system"], {})[record["id"]] = record
        return grouped

    async def _fetch_optional(self, systems, fetch, label):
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
