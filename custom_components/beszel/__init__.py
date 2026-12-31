"""The Beszel integration."""

import logging
import re

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import BeszelApiClient
from .const import (
    CONF_CONTAINERS,
    CONF_NETWORK_PROBES,
    DEFAULT_CONTAINERS,
    DEFAULT_NETWORK_PROBES,
    PLATFORMS,
)
from .coordinator import BeszelConfigEntry, BeszelDataUpdateCoordinator
from .entity import container_identifier, device_identifier, network_probes_identifier

_LOGGER = logging.getLogger(__name__)

# Entities of GPUs that Beszel names "N/A" used to be keyed by an ID that changes
# between boots, so each change stranded a set. They now use positional IDs.
_STALE_GPU_NAME = re.compile(r"N/A(?: \d+)? ")
_STALE_GPU_UNIQUE_ID = re.compile(r"_stats_g_\d+_(?:mt|mu|p|pp|u)$")
_STALE_GPU_TEMPERATURE_UNIQUE_ID = re.compile(r"_temperature_N/A(?: \d+)?$")


async def async_setup_entry(hass: HomeAssistant, entry: BeszelConfigEntry) -> bool:
    """Set up Beszel from a config entry."""
    api_client = BeszelApiClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )

    coordinator = BeszelDataUpdateCoordinator(
        hass,
        api_client=api_client,
        config_entry=entry,
    )

    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    _async_remove_disabled_devices(hass, entry)
    _async_remove_stale_gpu_entities(hass, entry)
    automatic_disk_entities = _automatic_disk_entities(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_restore_automatic_entity_ids(hass, automatic_disk_entities)

    return True


def _automatic_disk_entities(
    hass: HomeAssistant, entry: BeszelConfigEntry
) -> list[str]:
    """Return registry IDs of disk entities whose entity IDs are still automatic."""
    registry = er.async_get(hass)
    return [
        registry_entry.id
        for registry_entry in er.async_entries_for_config_entry(
            registry, entry.entry_id
        )
        if "_smart_" in registry_entry.unique_id
        and registry.async_regenerate_entity_id(registry_entry)
        == registry_entry.entity_id
    ]


def _async_restore_automatic_entity_ids(
    hass: HomeAssistant, registry_ids: list[str]
) -> None:
    """Follow disk name changes for entity IDs that were automatic before setup."""
    registry = er.async_get(hass)
    for registry_id in registry_ids:
        registry_entry = registry.async_get(registry_id)
        entity_id = registry.async_regenerate_entity_id(registry_entry)
        if entity_id != registry_entry.entity_id:
            registry.async_update_entity(
                registry_entry.entity_id, new_entity_id=entity_id
            )


def _async_remove_stale_gpu_entities(
    hass: HomeAssistant, entry: BeszelConfigEntry
) -> None:
    """Remove entities stranded by changing GPU keys, unless the user changed them."""
    device_registry = dr.async_get(hass)
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if not (
            _STALE_GPU_TEMPERATURE_UNIQUE_ID.search(registry_entry.unique_id)
            or (
                _STALE_GPU_UNIQUE_ID.search(registry_entry.unique_id)
                and _STALE_GPU_NAME.match(registry_entry.original_name or "")
            )
        ):
            continue
        if (
            registry_entry.name is not None
            or registry.async_regenerate_entity_id(registry_entry)
            != registry_entry.entity_id
        ):
            continue
        device = device_registry.async_get(registry_entry.device_id or "")
        _LOGGER.info(
            "Removing stale GPU entity %s of system %s on Beszel Hub %s",
            registry_entry.entity_id,
            device.name if device else None,
            entry.data[CONF_HOST],
        )
        registry.async_remove(registry_entry.entity_id)


def _async_remove_disabled_devices(
    hass: HomeAssistant, entry: BeszelConfigEntry
) -> None:
    """Remove devices, and their entities, for disabled options."""
    containers = entry.options.get(CONF_CONTAINERS, DEFAULT_CONTAINERS)
    network_probes = entry.options.get(CONF_NETWORK_PROBES, DEFAULT_NETWORK_PROBES)
    device_registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        if (
            not containers
            and any("_container_" in identifier for _, identifier in device.identifiers)
        ) or (
            not network_probes
            and network_probes_identifier(entry.entry_id) in device.identifiers
        ):
            device_registry.async_remove_device(device.id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Keep containers and network probes on for entries created before version 4."""
    if entry.version != 3:
        return False
    hass.config_entries.async_update_entry(
        entry,
        options={CONF_CONTAINERS: True, CONF_NETWORK_PROBES: True, **entry.options},
        version=4,
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BeszelConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: BeszelConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow removing devices for systems the Beszel Hub no longer reports."""
    if entry.state is not ConfigEntryState.LOADED:
        return True
    reported = set()
    for system_id, system in entry.runtime_data.data.items():
        reported.add(device_identifier(entry.entry_id, system_id))
        reported.update(
            container_identifier(entry.entry_id, system_id, container_id)
            for container_id in system.get("containers", {})
        )
    if any(system.get("network_probes") for system in entry.runtime_data.data.values()):
        reported.add(network_probes_identifier(entry.entry_id))
    return reported.isdisjoint(device_entry.identifiers)
