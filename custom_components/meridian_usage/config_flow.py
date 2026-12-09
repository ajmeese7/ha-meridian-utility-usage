"""Set up or reauthenticate one account per supported utility."""

from aiohttp import ClientError, ClientTimeout
from homeassistant.config_entries import ConfigFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
import voluptuous as vol

from . import account_store
from .const import CONF_PROVIDER, DOMAIN, PROVIDERS
from .history import UsageDataError
from .portal import MeridianPortal, PortalAccountMismatch, PortalAuthError


class MeridianUsageConfigFlow(ConfigFlow, domain=DOMAIN):
    """Read the utility's usage page before saving credentials."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        return await self._configure("user", user_input)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        old = self._get_reauth_entry()
        if user_input is not None:
            user_input = {**user_input, CONF_PROVIDER: old.data[CONF_PROVIDER]}
        return await self._configure("reauth_confirm", user_input, old)

    async def _configure(self, step, user_input, old=None):
        errors = {}
        if user_input is not None:
            provider = user_input[CONF_PROVIDER]
            await self.async_set_unique_id(provider)
            if old is None:
                self._abort_if_unique_id_configured()
            else:
                self._abort_if_unique_id_mismatch()
            account = await account_store(self.hass, provider).async_load()
            session = async_create_clientsession(
                self.hass, auto_cleanup=False, connector_owner=False, timeout=ClientTimeout(total=30)
            )
            try:
                client = MeridianPortal(session, provider, user_input[CONF_USERNAME], user_input[CONF_PASSWORD])
                await client.readings(account)
            except PortalAccountMismatch:
                errors["base"] = "account_mismatch"
            except PortalAuthError:
                errors["base"] = "invalid_auth"
            except (ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            except UsageDataError:
                errors["base"] = "unavailable_history"
            finally:
                session.detach()
            if not errors:
                if old is not None:
                    return self.async_update_reload_and_abort(old, data_updates=user_input)
                return self.async_create_entry(title=PROVIDERS[provider][0], data=user_input)
        fields = {}
        if old is None:
            fields[vol.Required(CONF_PROVIDER)] = vol.In({
                "york_electric": "York Electric Cooperative",
                "ycnga": "York County Natural Gas Authority",
            })
        fields[vol.Required(CONF_USERNAME)] = str
        fields[vol.Required(CONF_PASSWORD)] = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
        return self.async_show_form(step_id=step, data_schema=vol.Schema(fields), errors=errors)
