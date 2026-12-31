"""Sensor platform for Beszel."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import ATTR_OS, STATS_MAX_AGE
from .container import container_details, find_container_sensors
from .coordinator import BeszelConfigEntry, BeszelDataUpdateCoordinator
from .data import as_number
from .descriptions import (
    EXTRA_FS_SENSOR_DESCRIPTIONS,
    GPU_SENSOR_DESCRIPTIONS,
    INFO_SENSOR_DESCRIPTIONS,
    STATS_SENSOR_DESCRIPTIONS,
    BeszelSensorDescription,
    description_value,
)
from .entity import (
    BeszelEntity,
    EntityCandidate,
    async_discover_entities,
    container_identifier,
    device_details,
    device_identifier,
    mapping,
    os_icon,
)
from .network_probe import find_network_probe_sensors
from .smart import find_smart_sensors

# Words in Beszel temperature keys that have established capitalisation.
_TEMPERATURE_WORDS = {
    "amd": "AMD",
    "amdgpu": "AMDGPU",
    "cpu": "CPU",
    "gpu": "GPU",
    "jc42": "JC42",
    "lm63": "LM63",
    "mac": "MAC",
    "nvme": "NVMe",
    "phy": "PHY",
    "spd5118": "SPD5118",
}


def _temperature_name(key: str) -> str:
    """Return a readable name for a Beszel temperature key."""
    return " ".join(
        _TEMPERATURE_WORDS.get(word.lower(), word[:1].upper() + word[1:])
        for word in key.replace("_", " ").split()
    )


def _find_system_sensors(system_data: dict[str, Any]) -> Iterator[EntityCandidate]:
    """List the sensors for a system's own details and statistics."""
    for description in (*INFO_SENSOR_DESCRIPTIONS, *STATS_SENSOR_DESCRIPTIONS):
        yield BeszelSensor, f"{description.data_source}_{description.key}", description

    stats = mapping(system_data.get("stats"))
    for parent_key, descriptions, placeholder in (
        ("efs", EXTRA_FS_SENSOR_DESCRIPTIONS, "filesystem"),
        ("g", GPU_SENSOR_DESCRIPTIONS, "gpu"),
    ):
        items = mapping(stats.get(parent_key))
        for item_key in sorted(items, key=str):
            item = mapping(items.get(item_key))
            item_name = item.get("n") or item_key if parent_key == "g" else item_key
            for description in descriptions:
                yield (
                    BeszelNestedSensor,
                    f"stats_{parent_key}_{item_key}_{description.key}",
                    description,
                    parent_key,
                    item_key,
                    {placeholder: str(item_name)},
                )

    for temperature_key in sorted(mapping(stats.get("t")), key=str):
        yield BeszelTemperatureSensor, f"temperature_{temperature_key}", temperature_key


# Systems come first so their devices exist before the container devices under them.
SENSOR_FINDERS = (
    _find_system_sensors,
    find_container_sensors,
    find_network_probe_sensors,
    find_smart_sensors,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BeszelConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Beszel sensor entities based on a config entry."""
    coordinator = entry.runtime_data
    device_registry = dr.async_get(hass)

    def update_device(identifier: tuple[str, str], details: dict[str, Any]) -> None:
        device = device_registry.async_get_device_by_identifier(
            identifier, entry.entry_id
        )
        if device is None:
            return
        changes = {
            key: value
            for key, value in details.items()
            if value is not None and getattr(device, key) != value
        }
        if changes:
            device_registry.async_update_device(device.id, **changes)

    @callback
    def update_registered_devices() -> None:
        for system_id, system_data in coordinator.data.items():
            update_device(
                device_identifier(entry.entry_id, system_id),
                device_details(system_id, system_data),
            )
            for container_id, container in system_data.get("containers", {}).items():
                update_device(
                    container_identifier(entry.entry_id, system_id, container_id),
                    container_details(container_id, container),
                )

    update_registered_devices()
    entry.async_on_unload(coordinator.async_add_listener(update_registered_devices))
    async_discover_entities(hass, entry, async_add_entities, *SENSOR_FINDERS)


class BeszelCoordinatorSensor(BeszelEntity, SensorEntity):
    """Base class for a sensor associated with a Beszel system."""

    entity_description: BeszelSensorDescription

    @property
    def available(self) -> bool:
        """Keep stale measurements unavailable while retaining their cached values."""
        if not super().available:
            return False
        if self.entity_description.data_source == "status":
            return True
        if self.entity_description.data_source == "info":
            return self.is_up
        created = self.system_data.get("stats_created")
        timestamp = (
            dt_util.parse_datetime(created) if isinstance(created, str) else None
        )
        return (
            self.is_up
            and timestamp is not None
            and timestamp.tzinfo is not None
            and timedelta(0) <= dt_util.utcnow() - timestamp <= STATS_MAX_AGE
        )


class BeszelNestedSensor(BeszelCoordinatorSensor):
    """Sensor for a value nested within a Beszel statistics mapping."""

    def __init__(
        self,
        coordinator: BeszelDataUpdateCoordinator,
        system_id: str,
        unique_id: str,
        description: BeszelSensorDescription,
        parent_key: str,
        item_key: str,
        translation_placeholders: dict[str, str],
    ) -> None:
        """Initialise the nested sensor."""
        super().__init__(coordinator, system_id, unique_id, description)
        self._item_key = item_key
        self._parent_key = parent_key
        self._attr_translation_placeholders = translation_placeholders

    @property
    def native_value(self) -> Any:
        """Return the state of the sensor."""
        stats = mapping(self.system_data.get("stats"))
        item = mapping(stats.get(self._parent_key)).get(self._item_key)
        return description_value(mapping(item), self.entity_description)


class BeszelSensor(BeszelCoordinatorSensor):
    """Representation of a Beszel sensor."""

    @property
    def icon(self) -> str | None:
        """Return the sensor icon."""
        if self.entity_description.key == ATTR_OS:
            info = mapping(self.system_data.get("info"))
            return os_icon(info.get(ATTR_OS))
        return None

    @property
    def native_value(self) -> Any:
        """Return the state of the sensor."""
        description = self.entity_description
        if description.data_source == "status":
            status = str(self.system_data.get("status")).lower()
            return status if status in description.options else "unknown"
        return description_value(
            mapping(self.system_data.get(description.data_source)), description
        )


class BeszelTemperatureSensor(BeszelCoordinatorSensor):
    """Representation of a Beszel temperature sensor."""

    def __init__(
        self,
        coordinator: BeszelDataUpdateCoordinator,
        system_id: str,
        unique_id: str,
        temperature_key: str,
    ) -> None:
        """Initialise the temperature sensor."""
        self._temperature_key = temperature_key
        key_lower = temperature_key.lower()
        is_cpu_temperature = "cpu" in key_lower and "thermal" in key_lower
        translation_key = "cpu_temperature" if is_cpu_temperature else "temperature"
        super().__init__(
            coordinator,
            system_id,
            unique_id,
            BeszelSensorDescription(
                key=temperature_key,
                translation_key=translation_key,
                device_class=SensorDeviceClass.TEMPERATURE,
                native_unit_of_measurement=UnitOfTemperature.CELSIUS,
                state_class=SensorStateClass.MEASUREMENT,
            ),
        )
        if not is_cpu_temperature:
            self._attr_translation_placeholders = {
                "temperature": _temperature_name(temperature_key)
            }

    @property
    def native_value(self) -> Any:
        """Return the state of the sensor."""
        temperatures = mapping(mapping(self.system_data.get("stats")).get("t"))
        return as_number(temperatures.get(self._temperature_key))
