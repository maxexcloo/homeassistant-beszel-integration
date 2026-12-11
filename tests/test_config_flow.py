"""Tests for the Beszel config flow."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import ClientConnectionError
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_USER,
    SubentryFlowContext,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.beszel.api import BeszelApiAuthError
from custom_components.beszel.const import (
    CONF_CONTAINERS,
    CONF_NETWORK_PROBES,
    CONF_UPDATE_INTERVAL,
    DOMAIN,
    SUBENTRY_TYPE_SYSTEM,
)


async def test_user_flow_normalises_host(hass):
    """The user flow stores lower-case keys and a normalised host."""
    with (
        patch("custom_components.beszel.config_flow.BeszelApiClient") as api_class,
        patch("custom_components.beszel.async_setup_entry", return_value=True),
    ):
        api_class.return_value.async_authenticate = AsyncMock()
        api_class.return_value.host = "http://beszel.local"
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_USER},
            data={
                CONF_HOST: "beszel.local/",
                CONF_USERNAME: "user",
                CONF_PASSWORD: "password",
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_HOST: "http://beszel.local",
        CONF_PASSWORD: "password",
        CONF_USERNAME: "user",
    }
    assert result["result"].unique_id == "http://beszel.local_user"


async def test_user_flow_reports_invalid_authentication(hass):
    """Invalid credentials return the translated authentication error."""
    with patch("custom_components.beszel.config_flow.BeszelApiClient") as api_class:
        api_class.return_value.async_authenticate = AsyncMock(
            side_effect=BeszelApiAuthError("invalid credentials")
        )
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_USER},
            data={
                CONF_HOST: "beszel.local",
                CONF_PASSWORD: "wrong",
                CONF_USERNAME: "user",
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_reauthentication_updates_only_the_password(hass):
    """Reauthentication retains the configured Hub and username."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "http://beszel.local",
            CONF_PASSWORD: "old",
            CONF_USERNAME: "user",
        },
        unique_id="http://beszel.local_user",
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"entry_id": entry.entry_id, "source": SOURCE_REAUTH},
        data=entry.data,
    )
    assert result["step_id"] == "reauth_confirm"
    assert result["description_placeholders"] == {"name": entry.title}
    with (
        patch("custom_components.beszel.config_flow.BeszelApiClient") as api_class,
        patch.object(hass.config_entries, "async_reload", return_value=True) as reload,
    ):
        api_class.return_value.async_authenticate = AsyncMock()
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "new-password"}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {
        CONF_HOST: "http://beszel.local",
        CONF_PASSWORD: "new-password",
        CONF_USERNAME: "user",
    }
    reload.assert_awaited_once_with(entry.entry_id)


async def test_user_flow_aborts_for_configured_account(hass):
    """Adding the same Hub account twice aborts before creating an entry."""
    MockConfigEntry(domain=DOMAIN, unique_id="http://beszel.local_user").add_to_hass(
        hass
    )
    with patch("custom_components.beszel.config_flow.BeszelApiClient") as api_class:
        api_class.return_value.async_authenticate = AsyncMock()
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_USER},
            data={
                CONF_HOST: "beszel.local/",
                CONF_PASSWORD: "password",
                CONF_USERNAME: "user",
            },
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ClientConnectionError(), "cannot_connect"),
        (RuntimeError("unexpected"), "unknown"),
    ],
)
async def test_user_flow_reports_connection_and_unexpected_errors(hass, error, reason):
    """Connection failures and unexpected errors use distinct form errors."""
    with patch("custom_components.beszel.config_flow.BeszelApiClient") as api_class:
        api_class.return_value.async_authenticate = AsyncMock(side_effect=error)
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_USER},
            data={
                CONF_HOST: "beszel.local",
                CONF_PASSWORD: "password",
                CONF_USERNAME: "user",
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": reason}


async def test_reconfigure_updates_host_and_unique_id(hass):
    """Reconfiguration stores the normalised Hub and refreshes the entry identity."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "http://old.local",
            CONF_PASSWORD: "password",
            CONF_USERNAME: "user",
        },
        title="http://old.local",
        unique_id="http://old.local_user",
        options={CONF_UPDATE_INTERVAL: 7},
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    with (
        patch("custom_components.beszel.config_flow.BeszelApiClient") as api_class,
        patch.object(hass.config_entries, "async_reload", return_value=True),
    ):
        api_class.return_value.async_authenticate = AsyncMock()
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "new.local/",
                CONF_PASSWORD: "password",
                CONF_USERNAME: "user",
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "http://new.local"
    assert entry.title == "http://new.local"
    assert entry.unique_id == "http://new.local_user"
    assert entry.options == {CONF_UPDATE_INTERVAL: 7}


async def test_options_flow_updates_entry_interval(hass):
    """The entry options flow manages only the Hub-wide update interval."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "http://beszel.local",
            CONF_PASSWORD: "password",
            CONF_USERNAME: "user",
        },
        options={CONF_UPDATE_INTERVAL: 7},
    )
    entry.add_to_hass(hass)
    with patch.object(hass.config_entries, "async_reload", return_value=True):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_UPDATE_INTERVAL: 12}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_UPDATE_INTERVAL: 12}


async def test_reconfigure_rejects_another_configured_account(hass):
    """Reconfiguration cannot point an entry at another entry's Hub account."""
    MockConfigEntry(domain=DOMAIN, unique_id="http://other.local_user").add_to_hass(
        hass
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "http://old.local",
            CONF_PASSWORD: "password",
            CONF_USERNAME: "user",
        },
        unique_id="http://old.local_user",
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    with patch("custom_components.beszel.config_flow.BeszelApiClient") as api_class:
        api_class.return_value.async_authenticate = AsyncMock()
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "other.local",
                CONF_PASSWORD: "password",
                CONF_USERNAME: "user",
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "already_configured"}
    assert entry.unique_id == "http://old.local_user"
    assert entry.options == {}


async def test_subentry_reconfigure_removes_disabled_devices(hass):
    """A system's subentry switches gate its container device and probe entities."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "http://beszel.local",
            CONF_PASSWORD: "password",
            CONF_USERNAME: "user",
        },
        version=5,
        options={CONF_UPDATE_INTERVAL: 7},
        subentries_data=[
            {
                "subentry_type": SUBENTRY_TYPE_SYSTEM,
                "title": "Server",
                "data": {CONF_CONTAINERS: True, CONF_NETWORK_PROBES: True},
                "unique_id": "system",
            }
        ],
    )
    entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    sample = {
        "created": int(dt_util.utcnow().timestamp() * 1000),
        "total_count": 2,
        "success_count": 1,
        "res_sum": 12000,
        "res_min": 12000,
        "res_max": 12000,
    }
    with patch("custom_components.beszel.BeszelApiClient", autospec=True) as api_class:
        api = api_class.return_value
        api.host = "http://beszel.local"
        api.async_get_systems = AsyncMock(
            return_value=[{"id": "system", "name": "Server", "status": "up"}]
        )
        api.async_get_system_details = AsyncMock(return_value={})
        api.async_get_latest_system_stats = AsyncMock(return_value={})
        api.async_get_containers = AsyncMock(
            return_value=[
                {
                    "id": "c1",
                    "system": "system",
                    "cpu": 1,
                    "updated": dt_util.utcnow().timestamp() * 1000,
                }
            ]
        )
        api.async_get_network_monitors = AsyncMock(
            return_value=[
                {
                    "id": "one",
                    "system": "system",
                    "target": "example.com",
                    "protocol": "icmp",
                    "enabled": True,
                    "interval": 30,
                }
            ]
        )
        api.async_get_latest_network_monitor_stats = AsyncMock(
            return_value={"one": sample}
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = entry.runtime_data
        container = device_registry.async_get_device_by_identifier(
            (DOMAIN, f"{entry.entry_id}_system_container_c1"), entry.entry_id
        )
        assert container is not None
        assert (
            device_registry.async_get_device_by_identifier(
                (DOMAIN, f"{entry.entry_id}_network_probes"), entry.entry_id
            )
            is not None
        )
        probe_entities = [
            entity
            for entity in er.async_entries_for_config_entry(
                entity_registry, entry.entry_id
            )
            if "_probe_" in entity.unique_id
        ]
        assert len(probe_entities) == 4

        subentry = next(iter(entry.subentries.values()))
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_TYPE_SYSTEM),
            context=SubentryFlowContext(
                source="reconfigure", subentry_id=subentry.subentry_id
            ),
        )
        assert result["step_id"] == "reconfigure"
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"],
            {
                CONF_CONTAINERS: False,
                CONF_NETWORK_PROBES: False,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert subentry.data == {
        CONF_CONTAINERS: False,
        CONF_NETWORK_PROBES: False,
    }
    assert coordinator._containers_enabled("system") is False
    assert entry.runtime_data.update_interval == timedelta(minutes=7)
    assert device_registry.async_get(container.id) is None
    assert (
        device_registry.async_get_device_by_identifier(
            (DOMAIN, f"{entry.entry_id}_network_probes"), entry.entry_id
        )
        is None
    )
    assert not [
        entity
        for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id)
        if "_probe_" in entity.unique_id
    ]
