"""Diagnostics support for Beszel."""

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME

from .const import ATTR_SMART_SERIAL

TO_REDACT = {CONF_HOST, CONF_PASSWORD, CONF_USERNAME, ATTR_SMART_SERIAL, "target"}


async def async_get_config_entry_diagnostics(hass, entry):
    """Return the configuration and latest Hub data for a config entry."""
    return async_redact_data(
        {
            "config_entry": {"data": entry.data, "options": entry.options},
            "systems": (
                entry.runtime_data.data
                if entry.state is ConfigEntryState.LOADED
                else None
            ),
        },
        TO_REDACT,
    )
