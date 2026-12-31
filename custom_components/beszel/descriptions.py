"""System, filesystem and GPU sensor descriptions for Beszel."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)

from .const import (
    ATTR_AGENT_VERSION,
    ATTR_CORES,
    ATTR_CPU_MODEL,
    ATTR_KERNEL_VERSION,
    ATTR_OS,
)
from .data import as_number
from .entity import os_name

ValueFunction = Callable[[dict[str, Any]], Any]


@dataclass(frozen=True, kw_only=True)
class BeszelSensorDescription(SensorEntityDescription):
    """Describe a Beszel sensor."""

    data_source: str = "stats"
    entity_registry_enabled_default: bool = False
    value_fn: ValueFunction | None = None


_BATTERY_STATES = {
    0: "unknown",
    1: "empty",
    2: "full",
    3: "charging",
    4: "discharging",
    5: "idle",
}

# Beszel's binary capacities keep the existing decimal units.
_UNIT_SCALES = {
    PERCENTAGE: 1,
    UnitOfInformation.GIGABYTES: 1024**3 / 1_000_000_000,
    UnitOfInformation.MEGABYTES: 1024**2 / 1_000_000,
}


def _array_item(data: dict[str, Any], key: str, index: int) -> Any:
    """Return an item from a Beszel array metric."""
    values = data.get(key)
    if isinstance(values, (list, tuple)) and len(values) > index:
        return values[index]
    return None


def _megabytes_per_second(value: Any) -> float | None:
    """Return MB/s from a Beszel byte rate."""
    number = as_number(value)
    return None if number is None else number / 1_000_000


def _has_battery(data: dict[str, Any]) -> bool:
    """Return whether Beszel reports a battery."""
    values = data.get("bat")
    return (
        isinstance(values, (list, tuple))
        and len(values) >= 2
        and list(values[:2]) != [0, 0]
    )


def _battery_percent(data: dict[str, Any]) -> float | None:
    """Return the Beszel battery percentage."""
    value = as_number(_array_item(data, "bat", 0))
    return value if _has_battery(data) else None


def _battery_state(data: dict[str, Any]) -> str | None:
    """Return the Beszel battery charge state."""
    value = as_number(_array_item(data, "bat", 1))
    if value is None or not _has_battery(data):
        return None
    return _BATTERY_STATES.get(round(value), _BATTERY_STATES[0])


def _used_percent(data: dict[str, Any], total_key: str, used_key: str) -> float | None:
    """Return a percentage only when both source values are reported."""
    total = as_number(data.get(total_key))
    used = as_number(data.get(used_key))
    if not total or used is None:
        return None
    return used / total * 100


def _normalise_value(value: Any, native_unit: str | None) -> Any:
    """Normalise values whose Home Assistant representation is constrained."""
    if native_unit not in _UNIT_SCALES:
        return value
    number = as_number(value)
    return None if number is None else number * _UNIT_SCALES[native_unit]


def _uptime_value(data: dict[str, Any]) -> float | None:
    """Return a valid duration from a Beszel uptime value."""
    seconds = as_number(data.get("u"))
    if seconds is None or seconds < 0:
        return None
    return int(seconds) if seconds.is_integer() else seconds


def description_value(
    data: dict[str, Any], description: BeszelSensorDescription
) -> Any:
    """Apply the description's value function or its default conversion."""
    if description.value_fn:
        return description.value_fn(data)
    return _normalise_value(
        data.get(description.key), description.native_unit_of_measurement
    )


INFO_SENSOR_DESCRIPTIONS = (
    BeszelSensorDescription(
        key=ATTR_AGENT_VERSION,
        translation_key="agent_version",
        entity_registry_enabled_default=True,
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BeszelSensorDescription(
        key=ATTR_CORES,
        translation_key="cpu_cores",
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BeszelSensorDescription(
        key=ATTR_CPU_MODEL,
        translation_key="cpu_model",
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BeszelSensorDescription(
        key="t",
        translation_key="cpu_threads",
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BeszelSensorDescription(
        key="dt",
        translation_key="dashboard_temperature",
        data_source="info",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(data.get("dt")),
    ),
    BeszelSensorDescription(
        key="failed_services",
        translation_key="failed_services",
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _array_item(data, "sv", 1),
    ),
    BeszelSensorDescription(
        key=ATTR_KERNEL_VERSION,
        translation_key="kernel_version",
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    BeszelSensorDescription(
        key=ATTR_OS,
        translation_key="operating_system",
        entity_registry_enabled_default=True,
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: os_name(data.get(ATTR_OS)),
    ),
    BeszelSensorDescription(
        key="package_updates",
        translation_key="package_updates",
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _array_item(data, "pu", 0),
    ),
    BeszelSensorDescription(
        key="security_updates",
        translation_key="security_updates",
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _array_item(data, "pu", 1),
    ),
    BeszelSensorDescription(
        key="services",
        translation_key="services",
        data_source="info",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _array_item(data, "sv", 0),
    ),
    BeszelSensorDescription(
        key="u",
        translation_key="uptime",
        entity_registry_enabled_default=True,
        data_source="info",
        device_class=SensorDeviceClass.DURATION,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=_uptime_value,
    ),
)

STATS_SENSOR_DESCRIPTIONS = (
    BeszelSensorDescription(
        key="battery_percent",
        translation_key="battery_level",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_battery_percent,
    ),
    BeszelSensorDescription(
        key="battery_state",
        translation_key="battery_state",
        device_class=SensorDeviceClass.ENUM,
        options=sorted(_BATTERY_STATES.values()),
        value_fn=_battery_state,
    ),
    BeszelSensorDescription(
        key="cpu",
        translation_key="cpu_usage",
        entity_registry_enabled_default=True,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="disk_io_utilisation_percent",
        translation_key="disk_io_utilisation",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 2)),
    ),
    BeszelSensorDescription(
        key="disk_read_await_ms",
        translation_key="disk_read_await",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 3)),
    ),
    BeszelSensorDescription(
        key="dr",
        translation_key="disk_read_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _megabytes_per_second(_array_item(data, "dio", 0)),
    ),
    BeszelSensorDescription(
        key="disk_read_time_percent",
        translation_key="disk_read_time",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 0)),
    ),
    BeszelSensorDescription(
        key="d",
        translation_key="disk_total",
        device_class=SensorDeviceClass.DATA_SIZE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
    ),
    BeszelSensorDescription(
        key="dp",
        translation_key="disk_usage",
        entity_registry_enabled_default=True,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="du",
        translation_key="disk_used",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="disk_weighted_io_percent",
        translation_key="disk_weighted_io",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 5)),
    ),
    BeszelSensorDescription(
        key="disk_write_await_ms",
        translation_key="disk_write_await",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 4)),
    ),
    BeszelSensorDescription(
        key="dw",
        translation_key="disk_write_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _megabytes_per_second(_array_item(data, "dio", 1)),
    ),
    BeszelSensorDescription(
        key="disk_write_time_percent",
        translation_key="disk_write_time",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 1)),
    ),
    *(
        BeszelSensorDescription(
            key=f"load_average_{minutes}m",
            translation_key=f"load_average_{minutes}m",
            state_class=SensorStateClass.MEASUREMENT,
            value_fn=lambda data, index=index: as_number(
                _array_item(data, "la", index)
            ),
        )
        for index, minutes in enumerate((1, 5, 15))
    ),
    BeszelSensorDescription(
        key="mb",
        translation_key="memory_buffer_cache",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="m",
        translation_key="memory_total",
        device_class=SensorDeviceClass.DATA_SIZE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
    ),
    BeszelSensorDescription(
        key="mp",
        translation_key="memory_usage",
        entity_registry_enabled_default=True,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="mu",
        translation_key="memory_used",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="mz",
        translation_key="memory_zfs_arc",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="nr",
        translation_key="network_received_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _megabytes_per_second(_array_item(data, "b", 1)),
    ),
    BeszelSensorDescription(
        key="ns",
        translation_key="network_sent_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _megabytes_per_second(_array_item(data, "b", 0)),
    ),
    BeszelSensorDescription(
        key="status",
        translation_key="status",
        entity_registry_enabled_default=True,
        data_source="status",
        device_class=SensorDeviceClass.ENUM,
        options=["down", "paused", "pending", "unknown", "up"],
    ),
    BeszelSensorDescription(
        key="s",
        translation_key="swap_total",
        device_class=SensorDeviceClass.DATA_SIZE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
    ),
    BeszelSensorDescription(
        key="sp",
        translation_key="swap_usage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _used_percent(data, "s", "su"),
    ),
    BeszelSensorDescription(
        key="su",
        translation_key="swap_used",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)

EXTRA_FS_SENSOR_DESCRIPTIONS = (
    BeszelSensorDescription(
        key="io_utilisation_percent",
        translation_key="filesystem_io_utilisation",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 2)),
    ),
    BeszelSensorDescription(
        key="read_await_ms",
        translation_key="filesystem_read_await",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 3)),
    ),
    BeszelSensorDescription(
        key="r",
        translation_key="filesystem_read_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _megabytes_per_second(data.get("rb")),
    ),
    BeszelSensorDescription(
        key="read_time_percent",
        translation_key="filesystem_read_time",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 0)),
    ),
    BeszelSensorDescription(
        key="d",
        translation_key="filesystem_total",
        device_class=SensorDeviceClass.DATA_SIZE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
    ),
    BeszelSensorDescription(
        key="dp",
        translation_key="filesystem_usage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _used_percent(data, "d", "du"),
    ),
    BeszelSensorDescription(
        key="du",
        translation_key="filesystem_used",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="weighted_io_percent",
        translation_key="filesystem_weighted_io",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 5)),
    ),
    BeszelSensorDescription(
        key="write_await_ms",
        translation_key="filesystem_write_await",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 4)),
    ),
    BeszelSensorDescription(
        key="w",
        translation_key="filesystem_write_speed",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABYTES_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _megabytes_per_second(data.get("wb")),
    ),
    BeszelSensorDescription(
        key="write_time_percent",
        translation_key="filesystem_write_time",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: as_number(_array_item(data, "dios", 1)),
    ),
)

GPU_SENSOR_DESCRIPTIONS = (
    BeszelSensorDescription(
        key="mt",
        translation_key="gpu_memory_total",
        device_class=SensorDeviceClass.DATA_SIZE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfInformation.MEGABYTES,
    ),
    BeszelSensorDescription(
        key="mu",
        translation_key="gpu_memory_used",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.MEGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="pp",
        translation_key="gpu_package_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="p",
        translation_key="gpu_power_draw",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    BeszelSensorDescription(
        key="u",
        translation_key="gpu_usage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)
