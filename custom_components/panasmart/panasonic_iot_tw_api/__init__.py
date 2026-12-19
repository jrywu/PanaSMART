"""Control Taiwan Panasonic Smart App appliances on the LAN (TaiSEIA 101 over
the Wi-Fi module's SOAP port) and through the Smart App cloud."""
__version__ = "2.0.0"
import asyncio
import logging
import time
from .core import core
from .catalog import command_list_from_register, device_from_scan
from .PanasonicAppliance import PanasonicAppliance
from .local import (
    LocalError, LocalModule, mac_from_gwid, parse_local_hosts, read_arp_table,
    read_local_networks, scan_networks)
from .PanasonicAppliance import PanasonicAppliance as Appliance

_LOGGER = logging.getLogger(__name__)

PANASMARTHOST = 'ems2.panasonic.com.tw'
LOCAL_RESCAN_SECONDS = 600
LOCAL_FAILURES_BEFORE_RESCAN = 3

class PanasonicError(Exception):
    """Base error of this library."""


class AuthError(PanasonicError):
    """The Smart App server rejected the account or password."""


class CannotConnect(PanasonicError):
    """The Smart App server could not be reached or gave no usable answer."""


class panasonic_iot_tw_api:
    """Panasonic SMART appliances control interface with SAAnet 4 protocol."""

    def __init__(self, debug=False, token_path=None):
        """Initialize the interface. token_path: file to cache the Smart
        App token in (default: a file in the temp dir)."""
        self.appliances = None
        self.core = core(debug, token_path)
        self.local_hosts = {}
        self.cloud_only = set()
        self.local_enabled = False
        self._last_local_scan = None
        self.scanned_hosts = {}
        self.scanned_registers = {}
        
        
    async def init(self, username, password, session=None, host=PANASMARTHOST):
        self.appliances = await self.core.init(username, password, session, host)
        return self.appliances

    async def async_login(self, username, password, session=None,
                          host=PANASMARTHOST):
        """Sign in and list the appliances, raising AuthError or
        CannotConnect instead of returning None."""
        appliances = await self.init(username, password, session, host)
        if appliances is None:
            if getattr(self.core, 'last_login_error', None) == 'auth':
                raise AuthError('account or password rejected')
            raise CannotConnect('no appliance list from the server')
        return appliances

    def set_local_host(self, gwid, host):
        """Talk to the module with this GWID on the LAN at host (None turns it off)."""
        self.core.set_local_host(gwid, host)

    async def async_scan_local(self, networks=None):
        """Scan networks (default: the host's directly connected ones) for
        modules. Read-only. Returns [{'host', 'mac', 'xml', 'register'}] and
        remembers MAC -> host so resolving can use it like the ARP table."""
        if networks is None:
            loop = asyncio.get_running_loop()
            networks = await loop.run_in_executor(None, read_local_networks)
        found = await scan_networks(networks)
        self.scanned_hosts = {f['mac']: f['host'] for f in found if f['mac']}
        self.scanned_registers = {f['mac']: f['register'] for f in found
                                  if f['mac'] and f.get('register')}
        return found

    async def async_setup_local(self, hosts=None, arp=None, scan=False,
                                networks=None, cloud_only=None):
        """Turn on local control: find each appliance's Wi-Fi module on the
        LAN and use it first, with the cloud as fallback.

        hosts: {name or GWID: ip} or the same as 'key = ip, ...' text; these
        win over the ARP table. arp: {mac: ip} to use instead of reading
        /proc/net/arp. scan: also scan networks (default: the host's directly
        connected ones) when ARP and hosts leave an appliance without a module. Returns {appliance name: ip} for the modules in use.
        """
        if isinstance(hosts, str):
            hosts = parse_local_hosts(hosts)
        self.local_hosts = dict(hosts or {})
        self.cloud_only = {str(g).upper() for g in cloud_only or []}
        self.local_enabled = True
        if arp is None:
            loop = asyncio.get_running_loop()
            arp = await loop.run_in_executor(None, read_arp_table)
        await self.async_resolve_local(arp=arp, initial=not scan)
        await self.async_add_unlisted(arp)
        if scan and (any(not a.get_local_host() and
                         str(a.get_gwid()).upper() not in self.cloud_only
                         for a in self.appliances or []) or
                     self._pending_unlisted()):
            await self.async_scan_local(networks)
            await self.async_resolve_local(arp=arp, initial=True)
            await self.async_add_unlisted(arp)
        return self.get_local_hosts()

    def _pending_unlisted(self):
        return [d for d in getattr(self.core, 'unlisted_devices', [])
                if str(d.get('GWID')).upper() not in self.cloud_only]

    async def async_add_unlisted(self, arp=None):
        """Cloud devices the cloud gave no command list for: find their
        module on the LAN and build the list from its REGISTER answer.
        Returns the appliances added."""
        pending = self._pending_unlisted()
        if not pending:
            return []
        if arp is None:
            loop = asyncio.get_running_loop()
            arp = await loop.run_in_executor(None, read_arp_table)
        added = []
        for dev in pending:
            gwid = dev.get('GWID')
            mac = mac_from_gwid(gwid)
            ip = (self.local_hosts.get(gwid) or
                  self.local_hosts.get(dev.get('NickName')) or
                  arp.get(mac) or self.scanned_hosts.get(mac))
            if not ip:
                continue
            register = self.scanned_registers.get(mac)
            if register is None:
                if not await self.async_check_module(ip, mac):
                    continue
                try:
                    register = await LocalModule(ip).register()
                except LocalError as err:
                    _LOGGER.debug("%s: REGISTER failed: %s", dev.get('NickName'), err)
                    continue
            command_list = command_list_from_register(register)
            if not command_list['list']:
                _LOGGER.warning("%s (%s): no services this library knows.",
                                dev.get('NickName'), dev.get('Model'))
                continue
            dev['CommandList'] = command_list
            self.core.unlisted_devices.remove(dev)
            self.core.devices.append(dev)
            appliance = PanasonicAppliance(dev, self.core)
            appliance.set_register(register)
            self.core.appliances.append(appliance)
            if self.appliances is not self.core.appliances:
                if self.appliances is None:
                    self.appliances = []
                self.appliances.append(appliance)
            if dev.get('AreaID') and dev['AreaID'] not in self.core.area_list:
                self.core.area_list.append(dev['AreaID'])
            self.set_local_host(gwid, ip)
            _LOGGER.info("%s: command list built from its module at %s.",
                         dev.get('NickName'), ip)
            added.append(appliance)
        return added

    async def async_maintain_local(self, arp=None):
        """Call often. Every LOCAL_RESCAN_SECONDS, looks up again any
        appliance with no module, or whose module keeps failing."""
        if not self.local_enabled:
            return False
        if (self._last_local_scan is not None and
                time.monotonic() - self._last_local_scan < LOCAL_RESCAN_SECONDS):
            return False
        await self.async_resolve_local(arp=arp)
        return True

    async def async_resolve_local(self, arp=None, initial=False):
        """Set a module for appliances that have none, or whose module keeps
        failing. Manual entries win over the ARP table. A module is used only
        if its /device.xml reports the appliance's MAC (or the MAC can't be
        known from the GWID)."""
        self._last_local_scan = time.monotonic()
        if arp is None:
            loop = asyncio.get_running_loop()
            arp = await loop.run_in_executor(None, read_arp_table)
        for appliance in self.appliances or []:
            if str(appliance.get_gwid()).upper() in self.cloud_only:
                continue
            module = self.core.get_local_module(appliance.device)
            if module is not None and module.failures < LOCAL_FAILURES_BEFORE_RESCAN:
                continue
            gwid = appliance.get_gwid()
            mac = mac_from_gwid(gwid)
            ip = (self.local_hosts.get(gwid) or
                  self.local_hosts.get(appliance.get_name()) or
                  arp.get(mac) or
                  self.scanned_hosts.get(mac))
            if not ip:
                if initial:
                    _LOGGER.info("%s: no module found on the LAN, using the cloud.",
                                 appliance.get_name())
                continue
            if module is not None and module.host == ip:
                continue
            if not await self.async_check_module(ip, mac):
                _LOGGER.warning("%s: %s is not its module, using the cloud.",
                                appliance.get_name(), ip)
                continue
            self.set_local_host(gwid, ip)
            appliance.set_register(self.scanned_registers.get(mac))
            await appliance.async_load_register()
            _LOGGER.info("%s: using its module on the LAN at %s.",
                         appliance.get_name(), ip)

    @staticmethod
    async def async_check_module(ip, mac):
        """True when ip answers /device.xml with this MAC (or mac is None)."""
        try:
            info = await LocalModule(ip).device_xml()
        except LocalError as err:
            _LOGGER.debug("No module at %s: %s", ip, err)
            return False
        return not mac or info.get('mac') == mac

    def get_local_hosts(self):
        """{appliance name: ip} for appliances using a LAN module."""
        return {a.get_name(): a.get_local_host()
                for a in self.appliances or [] if a.get_local_host()}

    async def async_init_local_only(self, networks=None, names=None):
        """No cloud account: scan the LAN and make an appliance for every
        module that answers REGISTER. names: {GWID: name}. Returns them."""
        found = await self.async_scan_local(networks)
        names = {str(k).upper(): v for k, v in (names or {}).items()}
        self.appliances = []
        for item in found:
            device = device_from_scan(item, names.get((item.get('mac') or '').upper()))
            if device is None:
                continue
            appliance = PanasonicAppliance(device, self.core)
            appliance.set_register(item.get('register'))
            self.appliances.append(appliance)
            self.set_local_host(device['GWID'], item['host'])
        self.local_enabled = True
        self.core.cloud_control = False
        return self.appliances

    def set_cloud_control(self, enabled):
        """False keeps status and control on the LAN even with an account
        (the cloud then only lists devices and gives names)."""
        self.core.cloud_control = bool(enabled)

    def select_appliances(self, gwids):
        """Keep only the appliances whose GWID is in gwids (None keeps all)."""
        if gwids is None or self.appliances is None:
            return self.appliances
        wanted = {str(g).upper() for g in gwids}
        self.appliances = [a for a in self.appliances
                           if str(a.get_gwid()).upper() in wanted]
        return self.appliances

    def get_all_appliances(self):
        """Get all discovered appliances object list."""
        return self.appliances

    def get_appliance_by_name(self, name):
        """Get the appliance object by name."""
        if self.appliances is None:
            return None
        for appliance in self.appliances:
            if appliance.get_name() == name:
                return appliance
        return None
    
    
    def get_appliance_by_id(self, id):
        """Get the appliance object by id."""
        if self.appliances is None:
            return None
        for appliance in self.appliances:
            if appliance.get_id() == id:
                return appliance
        return None


    # async update all appliance status.
    async def async_update(self, force=False):
        """Async update status of all appliances.
        Return one success flag for each appliance.
        """
        results = []
        if self.appliances is not None:
            for appliance in self.appliances:
                results.append(await appliance.async_update(force=force))
        return results

