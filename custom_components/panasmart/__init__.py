"""PanaSMART: Home Assistant integration for Taiwan Panasonic Smart App appliances (LAN and cloud)."""
import inspect
import logging
from datetime import datetime, timedelta

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_USERNAME, CONF_PASSWORD, CONF_HOST
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .panasonic_iot_tw_api import AuthError, CannotConnect, panasonic_iot_tw_api
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from homeassistant.core import HomeAssistant
from homeassistant.const import Platform

from .const import (
    CONF_CLOUD_ONLY, CONF_CONTROL, CONF_DEVICES, CONF_MODE, CONTROL_LAN, MODE_LOCAL,
    CONF_LOCAL_CONTROL, CONF_LOCAL_HOSTS, CONF_LOCAL_INTERVAL, DATA_API,
    DATA_COORDINATOR, DEFAULT_LOCAL_INTERVAL, DOMAIN,
    STATUS_UPDATE_INTERVAL)
from .panasonic_iot_tw_api.local import parse_local_hosts  # noqa: F401

_LOGGER = logging.getLogger(__name__)


PARALLEL_UPDATES = 0

# List of platforms to support. There should be a matching .py file for each,
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR,
             Platform.CLIMATE, Platform.HUMIDIFIER, Platform.FAN,
             Platform.SWITCH, Platform.SELECT, Platform.NUMBER, Platform.BUTTON]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up PanaSMART from a config entry."""
    conf = entry.data
    pana_api = panasonic_iot_tw_api(
        token_path=hass.config.path('.storage', f'{DOMAIN}.{entry.entry_id}.token'))
    if conf.get(CONF_MODE) == MODE_LOCAL:
        await pana_api.async_init_local_only()
        if not pana_api.get_all_appliances():
            raise ConfigEntryNotReady('no Panasonic module answered on the LAN')
    else:
        try:
            await pana_api.async_login(
                conf[CONF_USERNAME], conf[CONF_PASSWORD],
                async_get_clientsession(hass), conf.get(CONF_HOST, 'ems2.panasonic.com.tw'))
        except AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except CannotConnect as err:
            raise ConfigEntryNotReady(str(err)) from err
        pana_api.set_cloud_control(entry.options.get(CONF_CONTROL) != CONTROL_LAN)
    hass.data.setdefault(DOMAIN, {})

    coordinator = PanasonicDataUpdateCoordinator(hass, pana_api, entry)
    # Local setup first: it can add appliances the cloud gave no command
    # list for (built from their module's REGISTER answer).
    await coordinator.async_setup_local()
    pana_api.all_appliances = list(pana_api.get_all_appliances() or [])
    pana_api.select_appliances(entry.options.get(CONF_DEVICES))
    await coordinator.async_config_entry_first_refresh()
    hass.data[DOMAIN][entry.entry_id] = {
        DATA_API: pana_api,
        DATA_COORDINATOR: coordinator,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    # This is called when an entry/configured device is to be removed. The class
    # needs to unload itself, and remove callbacks. See the classes for further
    # details
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)

    return unload_ok

class PanasonicDataUpdateCoordinator(DataUpdateCoordinator):
    """Coordinator that centralizes Panasonic cloud status polling."""

    def __init__(self, hass: HomeAssistant, pana_api: panasonic_iot_tw_api,
                 entry: ConfigEntry = None) -> None:
        """Initialize the coordinator."""
        self.api = pana_api
        self.entry = entry
        options = entry.options if entry is not None else {}
        self._local_enabled = options.get(CONF_LOCAL_CONTROL, True)
        self._local_hosts = options.get(CONF_LOCAL_HOSTS, '')
        self._local_interval = timedelta(
            seconds=options.get(CONF_LOCAL_INTERVAL, DEFAULT_LOCAL_INTERVAL))
        self._force_next_update = True
        self._last_status_refresh = None
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=STATUS_UPDATE_INTERVAL,
        )

    async def async_setup_local(self) -> None:
        """Find each appliance's Wi-Fi module on the LAN and use it first."""
        if not self._local_enabled:
            return
        await self.api.async_setup_local(
            self._local_hosts, scan=True,
            cloud_only=self.entry.options.get(CONF_CLOUD_ONLY) if self.entry else None)
        if self.api.get_local_hosts():
            self.update_interval = self._local_interval

    async def _async_update_data(self):
        """Fetch status and power-log data once and share it with entities."""
        force = self._force_next_update
        if self._local_enabled:
            try:
                await self.api.async_maintain_local()
            except Exception:
                _LOGGER.exception("Looking up Panasonic modules on the LAN failed.")
        try:
            await self._async_update_status(force)
        except Exception as err:
            raise UpdateFailed(f"PanaSMART update failed: {err}") from err
        # The library decides where energy comes from (the module's counter,
        # or the cloud log at most every 5 minutes).
        for appliance in self.api.get_all_appliances() or []:
            try:
                await appliance.async_update_energy()
            except Exception:
                _LOGGER.exception("Energy update failed for %s.",
                                  appliance.get_name())
        self._force_next_update = False

        return {
            "appliances": {
                appliance.get_id(): appliance
                for appliance in self.api.get_all_appliances() or []
            },
        }

    async def async_request_forced_refresh(self) -> None:
        """Request one refresh that bypasses the appliance-level safety lock."""
        self._force_next_update = True
        await self.async_request_refresh()

    async def _async_update_status(self, force: bool) -> None:
        """Refresh appliance status and remember the successful refresh time."""
        await self._async_update_api(force)
        self._last_status_refresh = datetime.now()

    async def _async_update_api(self, force: bool) -> None:
        """Refresh through the newest force path when available."""
        if force:
            appliances = self.api.get_all_appliances() or []
            if appliances and all(_supports_force(appliance.async_update) for appliance in appliances):
                results = []
                for appliance in appliances:
                    results.append(await appliance.async_update(force=True))
                _raise_if_all_failed(results)
                return

            _LOGGER.warning(
                "Panasonic appliance API does not support forced refresh yet; "
                "falling back to guarded refresh. Update panasonic_iot_tw_api "
                "to bypass the 5-minute lock after commands."
            )

        _raise_if_all_failed(await self.api.async_update())


def _raise_if_all_failed(results) -> None:
    """Raise UpdateFailed when every appliance status update failed."""
    if results and all(result is False for result in results):
        raise UpdateFailed("All Panasonic appliance status updates failed.")


def _supports_force(method) -> bool:
    """Return True if a callable accepts the force keyword."""
    return "force" in inspect.signature(method).parameters


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the cached Smart App token of a removed entry."""
    import os
    path = hass.config.path('.storage', f'{DOMAIN}.{entry.entry_id}.token')

    def _remove():
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    await hass.async_add_executor_job(_remove)
