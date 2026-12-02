"""DataUpdateCoordinator for SmartHub."""
import logging
from datetime import timedelta

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SmartHub, SmartHubAuthError, SmartHubException
from .const import CONF_UPDATE_INTERVAL, DEFAULT_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


class SmartHubCoordinator(DataUpdateCoordinator):
    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(
                hours=entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_INTERVAL)
            ),
        )
        self._client = None

    async def _async_update_data(self):
        session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=40),
            headers={"User-Agent": "Mozilla/5.0"},
        )
        try:
            client = SmartHub(session, self.config_entry.data["username"],
                              self.config_entry.data["password"])
            try:
                data = await client.update()
            except SmartHubAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except SmartHubException as err:
                raise UpdateFailed(str(err)) from err
            # successful update: keep the authenticated client warm for next cycle
            self._client = client
            return data
        finally:
            await session.close()
