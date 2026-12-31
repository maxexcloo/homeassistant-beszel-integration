"""Binary sensor platform for Beszel."""

from collections.abc import Iterator
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ATTR_SMART_STATE
from .coordinator import BeszelConfigEntry
from .entity import EntityCandidate, async_discover_entities
from .smart import BeszelSmartEntity

SMART_HEALTH = BinarySensorEntityDescription(
    key=ATTR_SMART_STATE,
    translation_key="smart_problem",
    device_class=BinarySensorDeviceClass.PROBLEM,
    entity_category=EntityCategory.DIAGNOSTIC,
)

_SMART_STATES = {"PASSED": False, "WARNING": True, "FAILED": True}


def _find_smart_problems(system_data: dict[str, Any]) -> Iterator[EntityCandidate]:
    """List the health sensor for each disk on a system."""
    for disk_id in system_data.get("smart_devices", {}):
        suffix = f"smart_{disk_id}_{SMART_HEALTH.key}"
        yield BeszelSmartProblem, suffix, SMART_HEALTH, disk_id


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BeszelConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up disk health sensors and discover later disk reports."""
    async_discover_entities(hass, entry, async_add_entities, _find_smart_problems)


class BeszelSmartProblem(BeszelSmartEntity, BinarySensorEntity):
    """Whether Beszel reported a problem with a disk."""

    @property
    def is_on(self) -> bool | None:
        """Report known problem and healthy states."""
        return _SMART_STATES.get(self.disk.get(ATTR_SMART_STATE))
