"""Config flow for the Beszel integration."""

import logging
from typing import Any

import voluptuous as vol
from aiohttp import ClientError
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigSubentryFlow,
    OptionsFlowWithReload,
    SubentryFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)

from .api import BeszelApiAuthError, BeszelApiClient, normalise_host, unique_id
from .const import (
    CONF_CONTAINERS,
    CONF_NETWORK_PROBES,
    CONF_SYSTEM_ID,
    CONF_UPDATE_INTERVAL,
    DEFAULT_CONTAINERS,
    DEFAULT_NETWORK_PROBES,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    SUBENTRY_TYPE_SYSTEM,
)
from .data import system_defaults

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
    }
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_UPDATE_INTERVAL, default=DEFAULT_UPDATE_INTERVAL): vol.All(
            NumberSelector(
                NumberSelectorConfig(
                    max=60,
                    min=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="min",
                )
            ),
            vol.Coerce(int),
        ),
    }
)

SUBENTRY_OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CONTAINERS, default=DEFAULT_CONTAINERS): BooleanSelector(),
        vol.Required(
            CONF_NETWORK_PROBES, default=DEFAULT_NETWORK_PROBES
        ): BooleanSelector(),
    }
)


async def _async_validate_input(hass, data):
    """Return form errors for Beszel connection details."""
    api_client = BeszelApiClient(
        async_get_clientsession(hass),
        data[CONF_HOST],
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
    )
    try:
        await api_client.async_authenticate()
    except BeszelApiAuthError:
        return {"base": "invalid_auth"}
    except ClientError, TimeoutError:
        return {"base": "cannot_connect"}
    except Exception:
        _LOGGER.exception(
            "Unexpected exception validating Beszel Hub %s", api_client.host
        )
        return {"base": "unknown"}
    return {}


async def _async_list_systems(hass, data):
    """List Hub systems to seed subentries; tolerate discovery failures."""
    api_client = BeszelApiClient(
        async_get_clientsession(hass),
        data[CONF_HOST],
        data[CONF_USERNAME],
        data[CONF_PASSWORD],
    )
    try:
        systems = await api_client.async_get_systems()
    except Exception:  # noqa: BLE001 - credentials validated; discovery must not block setup
        _LOGGER.debug(
            "Could not list Beszel systems while creating the entry for Beszel Hub %s",
            data[CONF_HOST],
        )
        return []
    return [
        system
        for system in systems
        if isinstance(system, dict) and system.get("id") is not None
    ]


class BeszelConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Beszel."""

    VERSION = 5
    MINOR_VERSION = 2

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry):
        """Return subentries supported by this integration."""
        return {SUBENTRY_TYPE_SYSTEM: BeszelSystemSubentryFlowHandler}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Return the options flow for the Hub-wide update interval."""
        return BeszelOptionsFlow()

    async def async_step_reauth(self, entry_data):
        """Start reauthentication for an existing entry."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        """Confirm updated credentials for an existing entry."""
        entry = self._get_reauth_entry()
        errors = {}

        if user_input is not None:
            data = {**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]}
            errors = await _async_validate_input(self.hass, data)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=data)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"name": entry.title},
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input=None):
        """Reconfigure an existing entry."""
        entry = self._get_reconfigure_entry()
        errors = {}

        if user_input is not None:
            connection = {
                key: user_input[key]
                for key in (CONF_HOST, CONF_USERNAME, CONF_PASSWORD)
            }
            errors = await _async_validate_input(self.hass, connection)
            if not errors:
                entry_unique_id = unique_id(
                    connection[CONF_HOST], connection[CONF_USERNAME]
                )
                existing_entry = (
                    self.hass.config_entries.async_entry_for_domain_unique_id(
                        DOMAIN, entry_unique_id
                    )
                )
                if existing_entry and existing_entry.entry_id != entry.entry_id:
                    errors["base"] = "already_configured"
                else:
                    host = normalise_host(connection[CONF_HOST])
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=entry_unique_id,
                        title=host,
                        data={**connection, CONF_HOST: host},
                    )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_DATA_SCHEMA,
                {key: entry.data[key] for key in (CONF_HOST, CONF_USERNAME)},
            ),
            errors=errors,
        )

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        errors = {}
        if user_input is not None:
            errors = await _async_validate_input(self.hass, user_input)
            if not errors:
                await self.async_set_unique_id(
                    unique_id(user_input[CONF_HOST], user_input[CONF_USERNAME])
                )
                self._abort_if_unique_id_configured()
                host = normalise_host(user_input[CONF_HOST])
                systems = await _async_list_systems(self.hass, user_input)
                subentries = [
                    {
                        "subentry_type": SUBENTRY_TYPE_SYSTEM,
                        "title": system.get("name") or f"System {system['id']}",
                        "data": system_defaults(),
                        "unique_id": str(system["id"]),
                    }
                    for system in systems
                ]
                return self.async_create_entry(
                    title=host,
                    data={**user_input, CONF_HOST: host},
                    subentries=subentries,
                )

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )


class BeszelOptionsFlow(OptionsFlowWithReload):
    """Handle Hub-wide options."""

    async def async_step_init(self, user_input=None):
        """Manage the update interval shared by all systems."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA,
                {
                    CONF_UPDATE_INTERVAL: self.config_entry.options.get(
                        CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
                    )
                },
            ),
        )


class BeszelSystemSubentryFlowHandler(ConfigSubentryFlow):
    """Handle adding a Beszel system as a subentry."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a monitored system as a subentry."""
        entry = self._get_entry()
        api_client = BeszelApiClient(
            async_get_clientsession(self.hass),
            entry.data[CONF_HOST],
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
        )
        try:
            systems = await api_client.async_get_systems()
        except BeszelApiAuthError:
            return self.async_abort(reason="invalid_auth")
        except ClientError, TimeoutError:
            return self.async_abort(reason="cannot_connect")
        except Exception:
            _LOGGER.exception(
                "Unexpected error listing Beszel systems for Beszel Hub %s",
                entry.data[CONF_HOST],
            )
            return self.async_abort(reason="unknown")

        configured = {
            subentry.unique_id
            for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_SYSTEM)
        }
        available = {
            str(system["id"]): system.get("name") or f"System {system['id']}"
            for system in systems
            if str(system["id"]) not in configured
        }
        if not available:
            return self.async_abort(reason="no_new_systems")

        if user_input is not None:
            system_id = user_input[CONF_SYSTEM_ID]
            if system_id not in available:
                return self.async_abort(reason="no_new_systems")
            return self.async_create_entry(
                title=available[system_id],
                data=system_defaults(),
                unique_id=system_id,
            )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SYSTEM_ID): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=key, label=name)
                                for key, name in available.items()
                            ]
                        )
                    )
                }
            ),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Edit a system's per-subentry options without changing its identity."""
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        if user_input is not None:
            return self.async_update_reload_and_abort(
                entry,
                subentry,
                data={**subentry.data, **user_input},
            )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                SUBENTRY_OPTIONS_SCHEMA,
                subentry.data,
            ),
        )
