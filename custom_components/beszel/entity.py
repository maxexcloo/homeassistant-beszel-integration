"""Shared entity helpers for the Beszel integration."""

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTR_AGENT_VERSION, ATTR_OS, DOMAIN, MANUFACTURER

# Beszel OS type codes mapped to display names and icons.
_OPERATING_SYSTEMS = {
    0: ("Linux", "mdi:linux"),
    1: ("Darwin (macOS)", "mdi:apple"),
    2: ("Windows", "mdi:microsoft-windows"),
    3: ("FreeBSD", "mdi:freebsd"),
}


def mapping(value):
    """Return a mapping or an empty mapping for unavailable data."""
    return value if isinstance(value, dict) else {}


def container_identifier(entry_id, system_id, container_id):
    """Return the device registry identifier for a container on a Beszel system."""
    return (DOMAIN, f"{entry_id}_{system_id}_container_{container_id}")


def device_identifier(entry_id, system_id):
    """Return the device registry identifier for a Beszel system."""
    return (DOMAIN, f"{entry_id}_{system_id}")


def entity_unique_id(entry_id, system_id, suffix):
    """Return the unique ID for an entity of a Beszel system."""
    return f"{DOMAIN}_{entry_id}_{system_id}_{suffix}"


def network_probes_identifier(entry_id):
    """Return the identifier of the Hub's shared Network Probes device."""
    return (DOMAIN, f"{entry_id}_network_probes")


def os_name(value):
    """Return the operating-system name for a Beszel type code."""
    return _OPERATING_SYSTEMS.get(value, (None, None))[0]


def os_icon(value):
    """Return the operating-system icon for a Beszel type code."""
    return _OPERATING_SYSTEMS.get(value, (None, None))[1]


def device_details(system_id, system_data):
    """Return registry details for a Beszel system."""
    info = mapping(system_data.get("info"))
    return {
        "model": os_name(info.get(ATTR_OS)),
        "name": system_data.get("name", system_id),
        "sw_version": info.get(ATTR_AGENT_VERSION),
    }


class BeszelEntity(CoordinatorEntity):
    """Base class for an entity associated with a Beszel system."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, system_id):
        """Initialise the system entity."""
        super().__init__(coordinator)
        self._system_id = system_id

    def _update_name_placeholders(self, placeholders):
        """Replace the name placeholders and drop the name cached from the old ones."""
        self._attr_translation_placeholders = placeholders
        self.__dict__.pop("name", None)

    @property
    def system_data(self):
        """Return current data for this entity's system."""
        return self.coordinator.data.get(self._system_id, {})

    @property
    def is_up(self):
        """Return whether Beszel reports this system as up."""
        return str(self.system_data.get("status")).lower() == "up"

    @property
    def available(self):
        """Return whether the Hub still reports this system."""
        return super().available and bool(self.system_data)

    @property
    def device_info(self):
        """Return current device information for the system."""
        details = device_details(self._system_id, self.system_data)
        device_info = {
            "identifiers": {
                device_identifier(
                    self.coordinator.config_entry.entry_id, self._system_id
                )
            },
            "manufacturer": MANUFACTURER,
            "name": details["name"],
        }
        if details["model"]:
            device_info["model"] = details["model"]
        if details["sw_version"]:
            device_info["sw_version"] = details["sw_version"]
        return device_info
