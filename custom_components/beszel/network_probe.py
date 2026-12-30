"""Network probe sensors grouped in a single device per Beszel Hub."""

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.util import dt as dt_util

from .const import MANUFACTURER
from .coordinator import BeszelDataUpdateCoordinator
from .data import as_number, probe_max_age
from .entity import (
    BeszelEntity,
    entity_unique_id,
    mapping,
    network_probes_identifier,
)

PROBE_SENSOR_DESCRIPTIONS = (
    SensorEntityDescription(
        key="response_time",
        translation_key="probe_response_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="res_min",
        translation_key="probe_min_response_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="res_max",
        translation_key="probe_max_response_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="packet_loss",
        translation_key="probe_packet_loss",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


def _probe_value(probe: dict[str, Any], key: str) -> float | None:
    stats = mapping(probe.get("stats"))
    total = as_number(stats.get("total_count"))
    successes = as_number(stats.get("success_count"))
    if total is None or total <= 0 or successes is None or not 0 <= successes <= total:
        return None
    if key == "packet_loss":
        return 100 * (total - successes) / total
    if successes == 0:
        return None
    value = as_number(stats.get("res_sum" if key == "response_time" else key))
    if value is None or value < 0:
        return None
    if key == "response_time":
        value /= successes
    return value / 1000


def _probe_unique_id(
    coordinator: BeszelDataUpdateCoordinator,
    system_id: str,
    monitor_id: str,
    description: SensorEntityDescription,
) -> str:
    return entity_unique_id(
        coordinator.config_entry.entry_id,
        system_id,
        f"probe_{monitor_id}_{description.key}",
    )


def create_network_probe_sensors(
    coordinator: BeszelDataUpdateCoordinator, known_unique_ids: set[str]
) -> list[BeszelNetworkProbeSensor]:
    """Discover probe measurements as they appear on any system."""
    entities = []
    for system_id, system in coordinator.data.items():
        for monitor_id, probe in system.get("network_probes", {}).items():
            for description in PROBE_SENSOR_DESCRIPTIONS:
                unique_id = _probe_unique_id(
                    coordinator, system_id, monitor_id, description
                )
                if (
                    unique_id not in known_unique_ids
                    and _probe_value(probe, description.key) is not None
                ):
                    entities.append(
                        BeszelNetworkProbeSensor(
                            coordinator, system_id, monitor_id, description
                        )
                    )
    return entities


class BeszelNetworkProbeSensor(BeszelEntity, SensorEntity):
    """A probe measurement belonging to the Hub's Network Probes device."""

    def __init__(
        self,
        coordinator: BeszelDataUpdateCoordinator,
        system_id: str,
        monitor_id: str,
        description: SensorEntityDescription,
    ) -> None:
        """Initialise the sensor with stable Hub, system and monitor identities."""
        super().__init__(coordinator, system_id)
        self.entity_description = description
        self._monitor_id = monitor_id
        self._attr_unique_id = _probe_unique_id(
            coordinator, system_id, monitor_id, description
        )
        self._attr_translation_placeholders = {"probe": self._probe_label(self.probe)}

    def _probe_label(self, probe: dict[str, Any]) -> str:
        protocol = probe.get("protocol")
        target = str(probe.get("target", self._monitor_id))
        if protocol == "tcp":
            if ":" in target and not target.startswith("["):
                target = f"[{target}]"
            target = f"{target}:{probe.get('port')}"
        system = self.system_data.get("name", self._system_id)
        return f"{system} {target} ({str(protocol or '').upper()})"

    @callback
    def _handle_coordinator_update(self) -> None:
        """Follow system and monitor changes, keeping the name of a removed probe."""
        if probe := self.probe:
            self._update_name_placeholders({"probe": self._probe_label(probe)})
        super()._handle_coordinator_update()

    @property
    def probe(self) -> dict[str, Any]:
        """Return the latest configuration and sample for this monitor."""
        return self.system_data.get("network_probes", {}).get(self._monitor_id, {})

    @property
    def available(self) -> bool:
        """Require an enabled probe on an online host with a fresh sample."""
        if not super().available or not self.is_up:
            return False
        probe = self.probe
        if probe.get("enabled") is not True:
            return False
        created = as_number(mapping(probe.get("stats")).get("created"))
        if created is None or created <= 0:
            return False
        age = dt_util.utcnow().timestamp() - created / 1000
        return 0 <= age <= probe_max_age(probe.get("interval"))

    @property
    def device_info(self) -> DeviceInfo:
        """Group every system's probes in one device scoped to this Hub entry."""
        return DeviceInfo(
            identifiers={
                network_probes_identifier(self.coordinator.config_entry.entry_id)
            },
            manufacturer=MANUFACTURER,
            translation_key="network_probes",
            configuration_url=f"{self.coordinator.api_client.host}/monitors",
        )

    @property
    def native_value(self) -> float | None:
        """Return packet loss or response time without fabricating measurements."""
        return _probe_value(self.probe, self.entity_description.key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Identify the probing system and target on the shared Hub device."""
        return {
            "system_id": self._system_id,
            "system": self.system_data.get("name", self._system_id),
            **{
                key: self.probe.get(key)
                for key in ("target", "protocol", "port", "interval")
            },
        }
