"""The Beszel integration."""
import logging
from collections import defaultdict
from types import MappingProxyType

_LOGGER = logging.getLogger(__name__)

from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import BeszelApiClient
from .const import (
    CONF_CONTAINERS,
    CONF_NETWORK_PROBES,
    DOMAIN,
    PLATFORMS,
    SUBENTRY_TYPE_SYSTEM,
)
from .coordinator import BeszelDataUpdateCoordinator
from .data import system_defaults
from .entity import container_identifier, device_identifier, network_probes_identifier

def _async_ensure_system_subentries(hass, entry, coordinator):
    """Create subentries for systems the Hub reports but no subentry covers."""
    known = {
        subentry.unique_id
        for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_SYSTEM)
    }
    added = False
    for system_id, system_data in coordinator.data.items():
        if str(system_id) in known:
            continue
        subentry = ConfigSubentry(
            subentry_type=SUBENTRY_TYPE_SYSTEM,
            title=system_data.get("name") or f"System {system_id}",
            unique_id=str(system_id),
            data=MappingProxyType(system_defaults(entry)),
        )
        hass.config_entries.async_add_subentry(entry, subentry)
        added = True
    if added:
        _LOGGER.debug("Discovered new Beszel systems; added config subentries")

async def async_setup_entry(hass, entry):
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
    _async_ensure_system_subentries(hass, entry, coordinator)
    _async_remove_disabled_devices(hass, entry, coordinator)
    automatic_disk_entities = _automatic_disk_entities(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_restore_automatic_entity_ids(hass, automatic_disk_entities)

    return True

def _automatic_disk_entities(hass, entry):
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

def _async_restore_automatic_entity_ids(hass, registry_ids):
    """Follow disk name changes for entity IDs that were automatic before setup."""
    registry = er.async_get(hass)
    for registry_id in registry_ids:
        registry_entry = registry.async_get(registry_id)
        entity_id = registry.async_regenerate_entity_id(registry_entry)
        if entity_id != registry_entry.entity_id:
            registry.async_update_entity(
                registry_entry.entity_id, new_entity_id=entity_id
            )

def _async_remove_disabled_devices(hass, entry, coordinator):
    """Remove devices, and their entities, for disabled per-system switches."""
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    probe_systems = {
        str(system_id)
        for system_id in (coordinator.data or {})
        if coordinator._network_probes_enabled(system_id)
    }
    # Drop each disabled system's probe entities, then the device if none remain.
    prefix = f"{DOMAIN}_{entry.entry_id}_"
    for reg_entry in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
        if not reg_entry.unique_id.startswith(prefix) or "_probe_" not in (
            reg_entry.unique_id
        ):
            continue
        system_id = reg_entry.unique_id[len(prefix) :].split("_", 1)[0]
        if system_id not in probe_systems:
            entity_registry.async_remove(reg_entry.entity_id)
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        if any("_container_" in identifier for _, identifier in device.identifiers):
            system_id = _system_id_from_device(entry.entry_id, device)
            if system_id is None or not coordinator._containers_enabled(system_id):
                device_registry.async_remove_device(device.id)
        elif (
            not probe_systems
            and network_probes_identifier(entry.entry_id) in device.identifiers
        ):
            device_registry.async_remove_device(device.id)

def _system_id_from_device(entry_id, device):
    """Return the system ID encoded in a Beszel device identifier, if any."""
    for domain, identifier in device.identifiers:
        if domain != DOMAIN or not identifier.startswith(f"{entry_id}_"):
            continue
        suffix = identifier[len(entry_id) + 1 :]
        if suffix == "network_probes":
            return None
        return suffix.split("_", 1)[0]
    return None

async def async_migrate_entry(hass, entry):
    """Migrate Beszel entries, including per-system config subentries."""
    if entry.version > 5:
        return False

    if entry.version == 3:
        # Keep containers and network probes on for pre-v4 entries.
        hass.config_entries.async_update_entry(
            entry,
            options={CONF_CONTAINERS: True, CONF_NETWORK_PROBES: True, **entry.options},
            version=4,
        )

    if entry.version < 5:
        hass.config_entries.async_update_entry(entry, version=5)

    if entry.minor_version < 2:
        device_registry = dr.async_get(hass)
        entity_registry = er.async_get(hass)
        devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)

        devices_by_system = defaultdict(list)
        for device in devices:
            system_id = _system_id_from_device(entry.entry_id, device)
            if system_id is not None:
                devices_by_system[system_id].append(device)

        for system_id, system_devices in devices_by_system.items():
            system_device = next(
                (
                    device
                    for device in system_devices
                    if device.via_device_id is None
                    and device_identifier(entry.entry_id, system_id)
                    in device.identifiers
                ),
                None,
            )
            if system_device is None:
                continue
            subentry = ConfigSubentry(
                subentry_type=SUBENTRY_TYPE_SYSTEM,
                title=system_device.name or system_id,
                unique_id=system_id,
                data=MappingProxyType(system_defaults(entry)),
            )
            hass.config_entries.async_add_subentry(entry, subentry)

            for device in system_devices:
                # Re-point entities first; re-parenting drops stale subentry IDs.
                for reg_entry in er.async_entries_for_device(
                    entity_registry, device.id, include_disabled_entities=True
                ):
                    entity_registry.async_update_entity(
                        reg_entry.entity_id,
                        config_subentry_id=subentry.subentry_id,
                    )
                device_registry.async_update_device(
                    device.id,
                    new_config_entry_id=entry.entry_id,
                    new_config_subentry_id=subentry.subentry_id,
                )

        hass.config_entries.async_update_entry(entry, minor_version=2)
        # Do not schedule a reload here; it races the in-progress setup.

    return True

async def async_unload_entry(hass, entry):
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

async def async_remove_config_entry_device(hass, entry, device_entry):
    """Allow removing devices for systems the Beszel Hub no longer reports."""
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