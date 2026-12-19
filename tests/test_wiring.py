"""Tests for the PanaSMART side of local control. Need homeassistant installed."""
import asyncio
import sys
import pathlib
from datetime import datetime, timedelta

import pytest

pytest.importorskip('homeassistant')
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))

from custom_components.panasonic_smart_app import (  # noqa: E402
    PanasonicDataUpdateCoordinator, parse_local_hosts)
from custom_components.panasonic_smart_app import config_flow  # noqa: E402,F401
from custom_components.panasonic_smart_app.panasonic_iot_tw_api import local  # noqa: E402
from custom_components.panasonic_smart_app.panasonic_iot_tw_api.core import core  # noqa: E402
from custom_components.panasonic_smart_app.panasonic_iot_tw_api.PanasonicAppliance import (  # noqa: E402
    PanasonicAppliance)
from custom_components.panasonic_smart_app.panasonic_iot_tw_api.core import (  # noqa: E402
    DEHUMIDIFIER_COMMAND_LIST)
import custom_components.panasonic_smart_app as integration  # noqa: E402

ARP = """IP address       HW type     Flags       HW address            Mask     Device
192.168.21.189   0x1         0x2         02:a0:b0:00:00:01     *        enp0s19
192.168.21.194   0x1         0x2         02:a0:b0:00:00:03     *        enp0s19
192.168.21.50    0x1         0x0         00:00:00:00:00:00     *        enp0s19
"""


def test_parse_local_hosts():
    assert parse_local_hosts('DehumiStudio = 192.168.21.189,\n02a0b0000003=192.168.21.194, junk') == {
        'DehumiStudio': '192.168.21.189', '02a0b0000003': '192.168.21.194'}
    assert parse_local_hosts('') == {}


def test_parse_arp():
    assert local.parse_arp_table(ARP) == {'02a0b0000001': '192.168.21.189',
                                          '02a0b0000003': '192.168.21.194'}


class FakeApi:
    def __init__(self, appliances, c):
        self.core = c
        self._appliances = appliances

    def get_all_appliances(self):
        return self._appliances

    def set_local_host(self, gwid, host):
        self.core.set_local_host(gwid, host)


class FakeHass:
    async def async_add_executor_job(self, func, *args):
        return func(*args)


def make(gwid, name):
    c = core()
    dev = {'DeviceID': 1, 'DeviceType': 4, 'NickName': name, 'AreaID': 1, 'ModelType': 'NNW-L',
           'Model': 'F-Y24EX', 'GWID': gwid, 'auth': 'x', 'CommandList': DEHUMIDIFIER_COMMAND_LIST}
    return c, PanasonicAppliance(dev, c)


def test_resolve_local(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    living = PanasonicAppliance({**studio.device, 'GWID': '02a0b0000003', 'NickName': 'DehumiLiving'}, c)
    other = PanasonicAppliance({**studio.device, 'GWID': 'aGVsbG8=', 'NickName': 'Other'}, c)
    coord = object.__new__(PanasonicDataUpdateCoordinator)
    coord.hass = FakeHass()
    coord.api = FakeApi([studio, living, other], c)
    coord._local_enabled = True
    coord._local_hosts = {'Other': '192.168.21.200'}
    coord._local_interval = timedelta(seconds=30)
    coord.update_interval = timedelta(minutes=5)
    monkeypatch.setattr(integration, 'read_arp_table', lambda: local.parse_arp_table(ARP))

    async def fake_xml(self):
        return {'192.168.21.189': {'mac': '02a0b0000001'},
                '192.168.21.194': {'mac': '02a0b0000003'},
                '192.168.21.200': {'mac': 'ffffffffffff'}}[self.host]
    monkeypatch.setattr(local.LocalModule, 'device_xml', fake_xml)

    asyncio.run(coord.async_setup_local())
    assert studio.get_local_host() == '192.168.21.189'
    assert living.get_local_host() == '192.168.21.194'
    assert other.get_local_host() == '192.168.21.200'   # MAC unknown: manual entry trusted
    assert studio.get_connection() == 'local'
    assert coord.update_interval == timedelta(seconds=30)


def test_dehumidifier_update_through_local(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    c.set_local_host('02a0b0000001', '192.168.21.189')

    async def fake_read_all(self, max_age=2.0):
        return {0x00: 1, 0x01: 6, 0x04: 4, 0x07: 57, 0x09: 0, 0x0A: 0, 0x0E: 0}
    monkeypatch.setattr(local.LocalModule, 'read_all', fake_read_all)
    studio.last_update = datetime.now()     # the 5-minute lock must not apply locally
    assert asyncio.run(studio.async_update()) is True
    status = studio.get_status()
    assert status['power'] == 'on' and status['humidity'] == 57
    assert status['target_humidity'] == 60 and status['tank_full'] is False
