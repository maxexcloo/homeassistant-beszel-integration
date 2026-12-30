"""Container sensors in a device per container under its Beszel system."""

from datetime import timedelta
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
    UnitOfDataRate,
    UnitOfInformation,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.util import dt as dt_util

from .const import MANUFACTURER, STATS_MAX_AGE
from .coordinator import BeszelDataUpdateCoordinator
from .data import as_number
from .entity import (
    BeszelEntity,
    container_identifier,
    device_identifier,
    entity_unique_id,
)

# Beszel DockerHealth codes in order.
HEALTH_STATES = ["none", "starting", "healthy", "unhealthy"]

CONTAINER_SENSOR_DESCRIPTIONS = (
    SensorEntityDescription(
        key="cpu",
        translation_key="container_cpu_usage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="health",
        translation_key="container_health",
        device_class=SensorDeviceClass.ENUM,
        options=HEALTH_STATES,
    ),
    SensorEntityDescription(
        key="memory",
        translation_key="container_memory_used",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.MEGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="net",
        translation_key="container_network_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="updated",
        translation_key="container_last_report",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


def container_details(container_id: str, container: dict[str, Any]) -> dict[str, Any]:
    """Return registry details for a container."""
    return {
        "model": container.get("image") or None,
        "name": container.get("name") or container_id,
    }


def _container_value(container: dict[str, Any], key: str) -> Any:
    value = as_number(container.get(key))
    if value is None or value < 0:
        return None
    if key == "health":
        return HEALTH_STATES[int(value)] if value < len(HEALTH_STATES) else None
    if key == "memory":
        # Beszel reports binary megabytes.
        return value * 1024**2 / 1_000_000
    if key == "net":
        # Beszel reports combined sent and received bytes per second.
        return value / 1_000_000
    if key == "updated":
        return dt_util.utc_from_timestamp(value / 1000) if value else None
    return value


def _container_unique_id(
    coordinator: BeszelDataUpdateCoordinator,
    system_id: str,
    container_id: str,
    description: SensorEntityDescription,
) -> str:
    return entity_unique_id(
        coordinator.config_entry.entry_id,
        system_id,
        f"container_{container_id}_{description.key}",
    )


def create_container_sensors(
    coordinator: BeszelDataUpdateCoordinator, known_unique_ids: set[str]
) -> list[BeszelContainerSensor]:
    """Discover container measurements as they appear on any system."""
    entities = []
    for system_id, system in coordinator.data.items():
        for container_id, container in system.get("containers", {}).items():
            for description in CONTAINER_SENSOR_DESCRIPTIONS:
                unique_id = _container_unique_id(
                    coordinator, system_id, container_id, description
                )
                if (
                    unique_id not in known_unique_ids
                    and _container_value(container, description.key) is not None
                ):
                    entities.append(
                        BeszelContainerSensor(
                            coordinator, system_id, container_id, description
                        )
                    )
    return entities


class BeszelContainerSensor(BeszelEntity, SensorEntity):
    """A container measurement in the container's own device."""

    def __init__(
        self,
        coordinator: BeszelDataUpdateCoordinator,
        system_id: str,
        container_id: str,
        description: SensorEntityDescription,
    ) -> None:
        """Initialise the sensor with stable Hub, system and container identities."""
        super().__init__(coordinator, system_id)
        self.entity_description = description
        self._container_id = container_id
        self._attr_unique_id = _container_unique_id(
            coordinator, system_id, container_id, description
        )

    @property
    def container(self) -> dict[str, Any]:
        """Return the latest report for this container."""
        return self.system_data.get("containers", {}).get(self._container_id, {})

    @property
    def available(self) -> bool:
        """Require a reported container and, for measurements, a fresh report."""
        if not super().available or not self.container:
            return False
        if self.entity_description.key == "updated":
            return True
        updated = _container_value(self.container, "updated")
        return (
            self.is_up
            and updated is not None
            and timedelta(0) <= dt_util.utcnow() - updated <= STATS_MAX_AGE
        )

    @property
    def device_info(self) -> DeviceInfo:
        """Group the container's sensors in a device under its system."""
        entry_id = self.coordinator.config_entry.entry_id
        device_info = DeviceInfo(
            identifiers={
                container_identifier(entry_id, self._system_id, self._container_id)
            },
            manufacturer=MANUFACTURER,
            **container_details(self._container_id, self.container),
        )
        system = dr.async_get(self.hass).async_get_device_by_identifier(
            device_identifier(entry_id, self._system_id), entry_id
        )
        if system is not None:
            device_info.via_device_id = system.id
        return device_info

    @property
    def native_value(self) -> Any:
        """Return the measurement without fabricating missing values."""
        return _container_value(self.container, self.entity_description.key)
