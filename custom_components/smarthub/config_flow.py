"""Config flow for SmartHub: login prompt + pull-interval options."""
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback

from .api import SmartHub, SmartHubAuthError, SmartHubException
from .const import CONF_UPDATE_INTERVAL, DEFAULT_INTERVAL, DOMAIN
import aiohttp


class SmartHubConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            username = user_input["username"].strip()
            session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30),
                headers={"User-Agent": "Mozilla/5.0"},
            )
            try:
                name = await SmartHub(session, username, user_input["password"]).validate()
            except SmartHubAuthError:
                errors["base"] = "invalid_auth"
            except SmartHubException:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                errors["base"] = "unknown"
            finally:
                await session.close()
            if not errors:
                await self.async_set_unique_id(username.lower())
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=name or username,
                    data={"username": username, "password": user_input["password"]},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("username"): str,
                    vol.Required("password"): str,
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SmartHubOptionsFlow()


class SmartHubOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_UPDATE_INTERVAL,
                        default=self.config_entry.options.get(
                            CONF_UPDATE_INTERVAL, DEFAULT_INTERVAL
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=168)),
                }
            ),
        )
