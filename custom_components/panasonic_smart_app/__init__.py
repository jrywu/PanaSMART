"""Platform for Panasonic Smart App Taiwan IoT support."""
import inspect
import logging
from datetime import datetime, timedelta

import voluptuous as vol

from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import CONF_USERNAME, CONF_PASSWORD, CONF_HOST
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .panasonic_iot_tw_api import panasonic_iot_tw_api

from homeassistant.core import HomeAssistant
from homeassistant.const import Platform

from .const import (
    CONF_LOCAL_CONTROL, CONF_LOCAL_HOSTS, CONF_LOCAL_INTERVAL, DATA_API,
    DATA_COORDINATOR, DEFAULT_LOCAL_INTERVAL, DOMAIN,
    LOCAL_FAILURES_BEFORE_RESCAN, LOCAL_RESCAN_INTERVAL,
    STATUS_UPDATE_INTERVAL)
from .panasonic_iot_tw_api.local import (
    LocalError, LocalModule, mac_from_gwid, read_arp_table)

_LOGGER = logging.getLogger(__name__)


PARALLEL_UPDATES = 0

# List of platforms to support. There should be a matching .py file for each,
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR,
             Platform.CLIMATE, Platform.HUMIDIFIER, Platform.FAN]


CONFIG_SCHEMA = vol.Schema({
    DOMAIN: vol.Schema({
        vol.Required(CONF_USERNAME): cv.string,
        vol.Required(CONF_PASSWORD): cv.string,
        vol.Optional(CONF_HOST, default='ems2.panasonic.com.tw'): cv.string,
    })
}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass, config):
    """Establish connection to Panasonic cloud server and
        discover connected devices in the specified account."""
    _LOGGER.debug("panasonic_smart_app.async_setup()")
    conf = config.get(DOMAIN)
    if conf is None:  #No user/passwd set in configuration.yaml.  Set api=noe and try to get user/passwd from config entry later
        hass.data.setdefault(DOMAIN, {}).update({DATA_API: None})
        return True
    pana_api = await pana_api_setup(hass, conf[CONF_USERNAME],
                                    conf[CONF_PASSWORD], conf[CONF_HOST])
    hass.data.setdefault(DOMAIN, {}).update({DATA_API: pana_api})

    hass.async_create_task(hass.config_entries.flow.async_init(
            DOMAIN, context={'source': SOURCE_IMPORT}, data={}
        ))
    return True

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Panasonic Smart App from a config entry."""
    conf = entry.data
    pana_api = hass.data.setdefault(DOMAIN, {}).get(DATA_API)
    if pana_api is None:
        _LOGGER.debug("panasonic_smart_app.async_setup_entry()")
        pana_api = await pana_api_setup(hass, conf[CONF_USERNAME],
                                        conf[CONF_PASSWORD], conf[CONF_HOST])
        hass.data[DOMAIN][DATA_API] = pana_api

    coordinator = PanasonicDataUpdateCoordinator(hass, pana_api, entry)
    await coordinator.async_setup_local()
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


def parse_local_hosts(text):
    """Parse the local_hosts option: 'name or GWID = IP' entries, split by
    commas or new lines. Returns {key: ip} with keys as typed."""
    hosts = {}
    for item in (text or '').replace('\n', ',').split(','):
        if '=' in item:
            key, ip = item.split('=', 1)
            if key.strip() and ip.strip():
                hosts[key.strip()] = ip.strip()
    return hosts

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    # This is called when an entry/configured device is to be removed. The class
    # needs to unload itself, and remove callbacks. See the classes for further
    # details
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)

    return unload_ok

async def pana_api_setup(hass, username, password, host):
    """Create a Panasonic Smart App API instance only once."""
    _LOGGER.debug("panasonic_smart_app.pana_api_setup()")

    pana_api = panasonic_iot_tw_api(True)
    appliances = await pana_api.init(
                    username, password,
                    async_get_clientsession(hass), host)

    if appliances is None:
        _LOGGER.error('Got nothing from Panasonic Smart App interface.')

    return pana_api


class PanasonicDataUpdateCoordinator(DataUpdateCoordinator):
    """Coordinator that centralizes Panasonic cloud status polling."""

    def __init__(self, hass: HomeAssistant, pana_api: panasonic_iot_tw_api,
                 entry: ConfigEntry = None) -> None:
        """Initialize the coordinator."""
        self.api = pana_api
        self.entry = entry
        options = entry.options if entry is not None else {}
        self._local_enabled = options.get(CONF_LOCAL_CONTROL, True)
        self._local_hosts = parse_local_hosts(options.get(CONF_LOCAL_HOSTS, ''))
        self._local_interval = timedelta(
            seconds=options.get(CONF_LOCAL_INTERVAL, DEFAULT_LOCAL_INTERVAL))
        self._last_local_scan = None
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
        await self._async_resolve_local(initial=True)
        if any(appliance.get_local_host()
               for appliance in self.api.get_all_appliances() or []):
            self.update_interval = self._local_interval

    async def _async_resolve_local(self, initial=False) -> None:
        """Set a module for appliances that have none, or whose module keeps
        failing. Manual entries win over the ARP table."""
        self._last_local_scan = datetime.now()
        arp = await self.hass.async_add_executor_job(read_arp_table)
        for appliance in self.api.get_all_appliances() or []:
            module = self.api.core.get_local_module(appliance.device)
            if module is not None and module.failures < LOCAL_FAILURES_BEFORE_RESCAN:
                continue
            gwid = appliance.get_gwid()
            mac = mac_from_gwid(gwid)
            ip = (self._local_hosts.get(gwid) or
                  self._local_hosts.get(appliance.get_name()) or
                  arp.get(mac))
            if not ip:
                if initial:
                    _LOGGER.info("%s: no module found on the LAN, using the cloud.",
                                 appliance.get_name())
                continue
            if module is not None and module.host == ip:
                continue
            if not await self._async_check_module(ip, mac):
                _LOGGER.warning("%s: %s is not its module, using the cloud.",
                                appliance.get_name(), ip)
                continue
            self.api.set_local_host(gwid, ip)
            _LOGGER.info("%s: using its module on the LAN at %s.",
                         appliance.get_name(), ip)

    async def _async_check_module(self, ip, mac) -> bool:
        """True when ip answers /device.xml with this MAC (or the MAC is unknown)."""
        try:
            info = await LocalModule(ip).device_xml()
        except LocalError as err:
            _LOGGER.debug("No module at %s: %s", ip, err)
            return False
        return not mac or info.get('mac') == mac

    async def _async_update_data(self):
        """Fetch status and power-log data once and share it with entities."""
        force = self._force_next_update
        if (self._local_enabled and self._last_local_scan is not None and
                datetime.now() - self._last_local_scan >= LOCAL_RESCAN_INTERVAL):
            try:
                await self._async_resolve_local()
            except Exception:
                _LOGGER.exception("Looking up Panasonic modules on the LAN failed.")
        try:
            await self._async_update_status(force)
        except Exception as err:
            raise UpdateFailed(f"Panasonic Smart App update failed: {err}") from err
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
