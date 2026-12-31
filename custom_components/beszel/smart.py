"""S.M.A.R.T. disk measurements reported by Beszel."""

from collections.abc import Iterator
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import callback
from homeassistant.helpers.entity import EntityDescription

from .const import (
    ATTR_SMART_ATTRIBUTES,
    ATTR_SMART_CYCLES,
    ATTR_SMART_HOURS,
    ATTR_SMART_MODEL,
    ATTR_SMART_NAME,
    ATTR_SMART_SERIAL,
    ATTR_SMART_TEMPERATURE,
)
from .coordinator import BeszelDataUpdateCoordinator
from .data import as_number
from .entity import BeszelEntity, EntityCandidate

SMART_SENSOR_DESCRIPTIONS = (
    SensorEntityDescription(
        key=ATTR_SMART_CYCLES,
        translation_key="smart_power_cycles",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        key=ATTR_SMART_HOURS,
        translation_key="smart_power_on_hours",
        device_class=SensorDeviceClass.DURATION,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    SensorEntityDescription(
        key=ATTR_SMART_TEMPERATURE,
        translation_key="smart_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="wear",
        translation_key="smart_wear",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


def _remaining_life(attributes: list[dict[str, Any]] | None) -> float | None:
    """Return the percentage of life left, or None when the disk does not report it."""
    # Beszel omits "n" when an attribute has no name.
    reports = {
        name: attribute
        for attribute in attributes or []
        if (name := attribute.get("n"))
    }

    def number(name: str, field: str) -> float | None:
        return as_number(reports.get(name, {}).get(field))

    if (used := number("PercentageUsed", "rv")) is not None:
        return max(0, 100 - used)
    for name in ("Wear_Leveling_Count", "Media_Wearout_Indicator"):
        if (life := number(name, "v")) is not None and life <= 100:
            return life
    # JEDEC eMMC estimates count 10% steps of life used; 0 means not defined.
    steps = max(
        number(name, "rv") or 0 for name in ("DeviceLifeTimeEstA", "DeviceLifeTimeEstB")
    )
    return max(0, 100 - 10 * steps) if steps else None


def _smart_value(disk: dict[str, Any], key: str) -> float | None:
    """Return the reported number, treating zero temperature as missing."""
    if key == "wear":
        return _remaining_life(disk.get(ATTR_SMART_ATTRIBUTES))
    value = as_number(disk.get(key))
    if value == 0 and key == ATTR_SMART_TEMPERATURE:
        return None
    return value


def _disk_label(disk: dict[str, Any], disk_id: str) -> str:
    """Name a disk by model and serial, which survive kernel device renumbering."""
    model = disk.get(ATTR_SMART_MODEL)
    serial = disk.get(ATTR_SMART_SERIAL) or ""
    parts = (model, serial[-4:]) if model else (serial,)
    return (
        " ".join(part for part in parts if part) or disk.get(ATTR_SMART_NAME) or disk_id
    )


def find_smart_sensors(system_data: dict[str, Any]) -> Iterator[EntityCandidate]:
    """List the sensors for each disk on a system."""
    for disk_id in system_data.get("smart_devices", {}):
        for description in SMART_SENSOR_DESCRIPTIONS:
            suffix = f"smart_{disk_id}_{description.key}"
            yield BeszelSmartSensor, suffix, description, disk_id


class BeszelSmartEntity(BeszelEntity):
    """An entity scoped to a disk record on a Beszel system."""

    def __init__(
        self,
        coordinator: BeszelDataUpdateCoordinator,
        system_id: str,
        unique_id: str,
        description: EntityDescription,
        disk_id: str,
    ) -> None:
        """Initialise the entity with the disk's stable Hub ID."""
        super().__init__(coordinator, system_id, unique_id, description)
        self._disk_id = disk_id
        self._attr_translation_placeholders = {"disk": _disk_label(self.disk, disk_id)}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Follow disk detail changes, keeping the name of a removed disk."""
        if disk := self.disk:
            self._update_name_placeholders({"disk": _disk_label(disk, self._disk_id)})
        super()._handle_coordinator_update()

    @property
    def disk(self) -> dict[str, Any]:
        """Return the last disk report from the Hub."""
        return self.system_data.get("smart_devices", {}).get(self._disk_id, {})

    @property
    def available(self) -> bool:
        """Keep the last report available until the Hub stops reporting the disk."""
        return super().available and bool(self.disk)


class BeszelSmartSensor(BeszelSmartEntity, SensorEntity):
    """A disk temperature, lifetime counter or remaining life."""

    @property
    def native_value(self) -> float | None:
        """Return the disk measurement."""
        return _smart_value(self.disk, self.entity_description.key)
