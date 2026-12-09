"""Publish Meridian utility usage as Home Assistant Recorder statistics."""

from datetime import date, datetime, timedelta
from decimal import Decimal
import logging

from aiohttp import ClientError, ClientTimeout
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_PROVIDER, DOMAIN, PROVIDERS
from .history import METER_TIMEZONE, UsageDataError, statistics
from .portal import MeridianPortal, PortalAuthError

_LOGGER = logging.getLogger(__name__)


def account_store(hass: HomeAssistant, provider: str) -> Store[str]:
    """Bind a provider's existing statistics to one account across reconfiguration."""
    return Store(hass, 1, f"{DOMAIN}.{provider}.account", private=True)


class UsageCoordinator(DataUpdateCoordinator):
    """Keep account history locally and refresh the provider once every 12 hours."""

    def __init__(self, hass, entry):
        provider = entry.data[CONF_PROVIDER]
        name, key, unit, unit_class = PROVIDERS[provider]
        super().__init__(hass, _LOGGER, name=name, config_entry=entry, update_interval=timedelta(hours=12), always_update=False)
        session = async_create_clientsession(
            hass, auto_cleanup=False, connector_owner=False, timeout=ClientTimeout(total=30)
        )
        self.session = session
        self.portal = MeridianPortal(session, provider, entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
        self.store = Store(hass, 1, f"{DOMAIN}.{provider}")
        self.account_store = account_store(hass, provider)
        self.account = None
        self.metadata = {
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": name,
            "source": DOMAIN,
            "statistic_id": f"{DOMAIN}:{key}",
            "unit_class": unit_class,
            "unit_of_measurement": unit,
        }
        self.history = {}

    async def _async_setup(self):
        saved = await self.store.async_load() or {}
        self.history = {date.fromisoformat(day): Decimal(amount) for day, amount in saved.items()}
        self.account = await self.account_store.async_load()

    async def _async_update_data(self):
        try:
            account, fresh = await self.portal.readings(self.account)
        except PortalAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (UsageDataError, ClientError, TimeoutError) as err:
            raise UpdateFailed(str(err)) from err
        if self.account is None:
            await self.account_store.async_save(account)
            self.account = account
        history = self.history | fresh
        if history != self.history:
            await self.store.async_save({day.isoformat(): str(amount) for day, amount in history.items()})
            self.history = history
        through = datetime.now(METER_TIMEZONE).date() - timedelta(days=1)
        if points := statistics(history, through=through):
            async_add_external_statistics(self.hass, self.metadata, points)
        return {"latest_day": max(fresh).isoformat()}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = UsageCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        coordinator.session.detach()
        raise
    entry.runtime_data = coordinator
    # A coordinator with only externally published statistics still needs a listener.
    entry.async_on_unload(coordinator.async_add_listener(lambda: None))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await entry.runtime_data.async_shutdown()
    entry.runtime_data.session.detach()
    return True
