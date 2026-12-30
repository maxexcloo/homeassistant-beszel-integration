"""API for Beszel."""

from asyncio import Lock
from datetime import datetime
from time import monotonic
from typing import Any

from aiohttp import ClientResponseError, ClientSession, ClientTimeout

from .const import (
    ATTR_SMART_ATTRIBUTES,
    ATTR_SMART_CYCLES,
    ATTR_SMART_HOURS,
    ATTR_SMART_MODEL,
    ATTR_SMART_NAME,
    ATTR_SMART_SERIAL,
    ATTR_SMART_STATE,
    ATTR_SMART_TEMPERATURE,
)

EMPTY_CHECK_INTERVAL = 3600
PAGE_SIZE = 500
TIMEOUT = ClientTimeout(total=30)


def normalise_host(host: str) -> str:
    """Return a Beszel Hub URL with a scheme and without a trailing slash."""
    if not host.startswith(("http://", "https://")):
        host = f"http://{host}"
    return host.rstrip("/")


class BeszelApiAuthError(Exception):
    """Custom exception for authentication errors."""


class BeszelApiClient:
    """Beszel API Client."""

    def __init__(
        self, session: ClientSession, host: str, username: str, password: str
    ) -> None:
        """Initialise the API client."""
        self._auth_lock = Lock()
        self._auth_collection: str | None = None
        self._empty_checked: float | None = None
        self._host = normalise_host(host)
        self._password = password
        self._session = session
        self._token: str | None = None
        self._username = username

    @property
    def host(self) -> str:
        """Return the normalised Beszel Hub URL."""
        return self._host

    async def async_authenticate(self) -> None:
        """Authenticate with the Beszel Hub."""
        last_error = None
        saw_auth_error = False
        for collection in ("_superusers", "users"):
            try:
                async with self._session.post(
                    f"{self._host}/api/collections/{collection}/auth-with-password",
                    json={"identity": self._username, "password": self._password},
                    timeout=TIMEOUT,
                ) as response:
                    response.raise_for_status()
                    self._token = (await response.json())["token"]
                    self._auth_collection = collection
                return
            except ClientResponseError as err:
                if err.status not in (400, 401, 403, 404):
                    raise
                if err.status != 404:
                    saw_auth_error = True
                last_error = err

        if not saw_auth_error:
            raise last_error
        raise BeszelApiAuthError("Authentication failed") from last_error

    async def _async_refresh_token(self, rejected_token: str | None) -> str:
        async with self._auth_lock:
            if self._token is None or self._token == rejected_token:
                await self.async_authenticate()
            return self._token

    async def _async_list(
        self, collection: str, params: dict[str, str] | None = None
    ) -> list[dict[str, Any]]:
        """Fetch every record of a collection, logging in again once if rejected."""
        token = self._token
        if token is None:
            token = await self._async_refresh_token(token)
        try:
            return await self._async_list_pages(collection, params, token)
        except ClientResponseError as err:
            if err.status not in (401, 403):
                raise
        # Tokens expire, so only a rejected fresh token means invalid credentials.
        token = await self._async_refresh_token(token)
        try:
            return await self._async_list_pages(collection, params, token)
        except ClientResponseError as err:
            if err.status in (401, 403):
                if self._token == token:
                    self._token = None
                raise BeszelApiAuthError("Beszel Hub rejected the session") from err
            raise

    async def _async_list_pages(
        self, collection: str, params: dict[str, str] | None, token: str
    ) -> list[dict[str, Any]]:
        """Fetch every page of a collection's records."""
        records: list[dict[str, Any]] = []
        page = 1
        while True:
            async with self._session.get(
                f"{self._host}/api/collections/{collection}/records",
                headers={"Authorization": token},
                params={
                    **(params or {}),
                    "page": page,
                    "perPage": PAGE_SIZE,
                    "skipTotal": "true",
                },
                timeout=TIMEOUT,
            ) as response:
                response.raise_for_status()
                items = (await response.json())["items"]
            records.extend(items)
            if len(items) < PAGE_SIZE:
                return records
            page += 1

    async def _async_optional_list(
        self, collection: str, params: dict[str, str] | None = None
    ) -> list[dict[str, Any]]:
        """Fetch a collection that older Hubs do not have."""
        try:
            return await self._async_list(collection, params)
        except ClientResponseError as err:
            if err.status == 404:
                return []
            raise

    async def async_get_latest_system_stats(
        self, since: datetime
    ) -> dict[str, dict[str, Any]]:
        """Fetch each system's latest one-minute record created since a UTC time."""
        records = await self._async_list(
            "system_stats",
            {
                "filter": f'type="1m" && created>="{since:%Y-%m-%d %H:%M:%S}.000Z"',
                "sort": "-created",
            },
        )
        latest: dict[str, dict[str, Any]] = {}
        for record in records:
            latest.setdefault(record["system"], record)
        return latest

    async def async_get_system_details(self) -> dict[str, dict[str, Any]]:
        """Fetch static system details keyed by system ID."""
        return {
            str(record["system"]): record
            for record in await self._async_list("system_details")
            if record.get("system")
        }

    async def async_get_systems(self) -> list[dict[str, Any]]:
        """Fetch all systems from the Beszel Hub."""
        params = {"sort": "-status,name"}
        systems = await self._async_list("systems", params)
        if systems:
            self._empty_checked = None
            return systems
        if (
            self._empty_checked is not None
            and monotonic() - self._empty_checked < EMPTY_CHECK_INTERVAL
        ):
            return systems

        # PocketBase applies list rules anonymously when the token has expired, so
        # check a newly empty list at once, then hourly while it stays empty.
        async with self._auth_lock:
            try:
                async with self._session.post(
                    f"{self._host}/api/collections/{self._auth_collection}/auth-refresh",
                    headers={"Authorization": self._token},
                    timeout=TIMEOUT,
                ) as response:
                    response.raise_for_status()
                    self._token = (await response.json())["token"]
            except ClientResponseError as err:
                if err.status != 401:
                    raise
                await self.async_authenticate()
            else:
                self._empty_checked = monotonic()
                return systems

        return await self._async_list("systems", params)

    async def async_get_containers(self) -> list[dict[str, Any]]:
        """Fetch container records, treating Hubs without containers as having none."""
        return await self._async_optional_list("containers")

    async def async_get_network_monitors(self) -> list[dict[str, Any]]:
        """Fetch monitors, treating pre-0.20 Hubs as having no probes."""
        return await self._async_optional_list("network_monitors")

    async def async_get_smart_devices(self) -> list[dict[str, Any]]:
        """Fetch reported drives, treating Hubs without S.M.A.R.T. as having none."""
        fields = (
            "id",
            "system",
            ATTR_SMART_ATTRIBUTES,
            ATTR_SMART_CYCLES,
            ATTR_SMART_HOURS,
            ATTR_SMART_MODEL,
            ATTR_SMART_NAME,
            ATTR_SMART_SERIAL,
            ATTR_SMART_STATE,
            ATTR_SMART_TEMPERATURE,
        )
        return await self._async_optional_list(
            "smart_devices", {"fields": ",".join(fields)}
        )

    async def async_get_latest_network_monitor_stats(
        self, since: float
    ) -> dict[str, dict[str, Any]]:
        """Fetch each monitor's latest one-minute sample created since a Unix ms time."""
        records = await self._async_list(
            "network_monitor_stats",
            {"filter": f'type="1m" && created>={int(since)}', "sort": "-created"},
        )
        latest: dict[str, dict[str, Any]] = {}
        for record in records:
            latest.setdefault(record["monitor"], record)
        return latest
