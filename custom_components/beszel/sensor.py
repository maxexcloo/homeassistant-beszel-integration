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


_PLACEHOLDER_GPU_NAME = "N/A"


def _temperature_name(key: str) -> str:
    """Return a readable name for a Beszel temperature key."""
    return " ".join(
        _TEMPERATURE_WORDS.get(word.lower(), word[:1].upper() + word[1:])
        for word in key.replace("_", " ").split()
    )


def _is_placeholder_gpu(key: str, item: dict[str, Any]) -> bool:
    """Return whether Beszel could not name a GPU.

    The agent's rocm-smi collector keys AMD GPUs by the kernel's GUID, which
    changes between boots, and names them "N/A" when the card series is unknown.
    Beszel appends the key to names shared by several GPUs.
    """
    return item.get("n") in (_PLACEHOLDER_GPU_NAME, f"{_PLACEHOLDER_GPU_NAME} {key}")


def placeholder_gpu_keys(stats: dict[str, Any]) -> list[str]:
    """Return the keys of a system's unnamed GPUs in a stable order.

    Total memory is the only lasting detail Beszel reports for them, so the
    largest GPU comes first and the changing key only separates equal ones.
    """
    gpus = mapping(stats.get("g"))
    keys = [key for key in gpus if _is_placeholder_gpu(key, mapping(gpus[key]))]
    return sorted(
        keys,
        key=lambda key: (
            -(as_number(gpus[key].get("mt")) or 0),
            as_number(key) or 0,
            key,
        ),
    )


def _find_system_sensors(system_data: dict[str, Any]) -> Iterator[EntityCandidate]:
    """List the sensors for a system's own details and statistics."""
    for description in (*INFO_SENSOR_DESCRIPTIONS, *STATS_SENSOR_DESCRIPTIONS):
        yield BeszelSensor, f"{description.data_source}_{description.key}", description

    stats = mapping(system_data.get("stats"))
    placeholder_gpus = placeholder_gpu_keys(stats)
    for parent_key, descriptions, placeholder in (
        ("efs", EXTRA_FS_SENSOR_DESCRIPTIONS, "filesystem"),
        ("g", GPU_SENSOR_DESCRIPTIONS, "gpu"),
    ):
        items = mapping(stats.get(parent_key))
        for item_key in sorted(items, key=str):
            if parent_key == "g" and item_key in placeholder_gpus:
                continue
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

    # Unnamed GPUs are identified by position, since their keys and names change.
    gpus = mapping(stats.get("g"))
    placeholder_names = {gpus[key]["n"] for key in placeholder_gpus}
    for position in range(len(placeholder_gpus)):
        for description in GPU_SENSOR_DESCRIPTIONS:
            yield (
                BeszelPlaceholderGpuSensor,
                f"stats_g_placeholder_{position + 1}_{description.key}",
                description,
                position,
            )
        yield (
            BeszelPlaceholderGpuTemperatureSensor,
            f"temperature_placeholder_gpu_{position + 1}",
            position,
        )

    for temperature_key in sorted(mapping(stats.get("t")), key=str):
        if temperature_key not in placeholder_names:
            yield (
                BeszelTemperatureSensor,
                f"temperature_{temperature_key}",
                temperature_key,
            )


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


class BeszelPlaceholderGpuSensor(BeszelCoordinatorSensor):
    """Sensor for a GPU that Beszel reports without a lasting key or name."""

    def __init__(
        self,
        coordinator: BeszelDataUpdateCoordinator,
        system_id: str,
        unique_id: str,
        description: BeszelSensorDescription,
        position: int,
    ) -> None:
        """Initialise the sensor for the GPU at a position among unnamed GPUs."""
        super().__init__(coordinator, system_id, unique_id, description)
        self._position = position
        self._attr_translation_placeholders = {"gpu": f"GPU {position + 1}"}

    @property
    def native_value(self) -> Any:
        """Return the state of the sensor."""
        stats = mapping(self.system_data.get("stats"))
        keys = placeholder_gpu_keys(stats)
        if self._position >= len(keys):
            return None
        return description_value(
            mapping(stats["g"][keys[self._position]]), self.entity_description
        )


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


class BeszelPlaceholderGpuTemperatureSensor(BeszelTemperatureSensor):
    """Temperature of a GPU that Beszel reports without a lasting key or name."""

    def __init__(
        self,
        coordinator: BeszelDataUpdateCoordinator,
        system_id: str,
        unique_id: str,
        position: int,
    ) -> None:
        """Initialise the sensor for the GPU at a position among unnamed GPUs."""
        super().__init__(coordinator, system_id, unique_id, f"GPU {position + 1}")
        self._position = position

    @property
    def native_value(self) -> Any:
        """Return the temperature Beszel lists under the GPU's current name."""
        stats = mapping(self.system_data.get("stats"))
        keys = placeholder_gpu_keys(stats)
        if self._position >= len(keys):
            return None
        name = stats["g"][keys[self._position]]["n"]
        return as_number(mapping(stats.get("t")).get(name))
