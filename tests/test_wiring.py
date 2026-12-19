"""Tests for the PanaSMART side of local control. Need homeassistant installed."""
import asyncio
import sys
import pathlib
from datetime import datetime, timedelta

import pytest

pytest.importorskip('homeassistant')
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))

from custom_components.panasmart import (  # noqa: E402
    PanasonicDataUpdateCoordinator, parse_local_hosts)
from custom_components.panasmart import config_flow  # noqa: E402
from custom_components.panasmart.panasonic_iot_tw_api import panasonic_iot_tw_api  # noqa: E402
libapi = sys.modules["custom_components.panasmart.panasonic_iot_tw_api"]  # noqa: E402
from custom_components.panasmart.panasonic_iot_tw_api import local  # noqa: E402
from custom_components.panasmart.panasonic_iot_tw_api.core import core  # noqa: E402
from custom_components.panasmart.panasonic_iot_tw_api.PanasonicAppliance import (  # noqa: E402
    PanasonicAppliance)
from custom_components.panasmart.panasonic_iot_tw_api.core import (  # noqa: E402
    DEHUMIDIFIER_COMMAND_LIST)
import custom_components.panasmart as integration  # noqa: E402

@pytest.fixture(autouse=True)
def no_real_scan(monkeypatch):
    """Never scan the test machine's own networks."""
    monkeypatch.setattr(libapi, 'read_local_networks', lambda: [])

    async def no_register(self):
        return None
    monkeypatch.setattr(local.LocalModule, 'register', no_register)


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


def FakeApi(appliances, c):
    api = panasonic_iot_tw_api()
    api.core = c
    api.appliances = appliances
    return api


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
    coord.entry = None
    coord.hass = FakeHass()
    coord.api = FakeApi([studio, living, other], c)
    coord._local_enabled = True
    coord._local_hosts = 'Other = 192.168.21.200'
    coord._local_interval = timedelta(seconds=30)
    coord.update_interval = timedelta(minutes=5)
    monkeypatch.setattr(libapi, 'read_arp_table', lambda: local.parse_arp_table(ARP))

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


def _coord(appliances, c, **opts):
    coord = object.__new__(PanasonicDataUpdateCoordinator)
    coord.entry = None
    coord.hass = FakeHass()
    coord.api = FakeApi(appliances, c)
    coord._local_enabled = opts.get('enabled', True)
    coord._local_hosts = opts.get('hosts', '')
    coord._local_interval = timedelta(seconds=30)
    coord.update_interval = timedelta(minutes=5)
    return coord


def test_local_disabled_keeps_cloud_interval(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    monkeypatch.setattr(libapi, 'read_arp_table', lambda: local.parse_arp_table(ARP))
    coord = _coord([studio], c, enabled=False)
    asyncio.run(coord.async_setup_local())
    assert studio.get_local_host() is None and coord.update_interval == timedelta(minutes=5)


def test_no_module_found_keeps_cloud_interval(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    monkeypatch.setattr(libapi, 'read_arp_table', lambda: {})
    coord = _coord([studio], c)
    asyncio.run(coord.async_setup_local())
    assert studio.get_connection() == 'cloud' and coord.update_interval == timedelta(minutes=5)


def test_wrong_mac_at_ip_is_not_used(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    monkeypatch.setattr(libapi, 'read_arp_table', lambda: {})

    async def other_device(self):
        return {'mac': '02a0b0000002'}
    monkeypatch.setattr(local.LocalModule, 'device_xml', other_device)
    coord = _coord([studio], c, hosts='DehumiStudio=192.168.21.190')
    asyncio.run(coord.async_setup_local())
    assert studio.get_local_host() is None


def test_failing_module_is_looked_up_again(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    c.set_local_host('02a0b0000001', '192.168.21.189')
    c.get_local_module(studio.device).failures = 3
    monkeypatch.setattr(libapi, 'read_arp_table', lambda: {'02a0b0000001': '192.168.21.201'})

    async def xml(self):
        return {'mac': '02a0b0000001'}
    monkeypatch.setattr(local.LocalModule, 'device_xml', xml)
    coord = _coord([studio], c)
    asyncio.run(coord.api.async_resolve_local())
    assert studio.get_local_host() == '192.168.21.201' and studio.get_connection() == 'local'


def test_energy_comes_from_the_library_each_refresh(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    coord = _coord([studio], c)
    coord._force_next_update = False
    calls = {'status': 0, 'energy': 0}

    async def status(force):
        calls['status'] += 1

    async def energy(now=None, force_cloud=False):
        calls['energy'] += 1
        return True
    monkeypatch.setattr(coord, '_async_update_status', status)
    monkeypatch.setattr(studio, 'async_update_energy', energy)
    data = asyncio.run(coord._async_update_data())
    asyncio.run(coord._async_update_data())
    assert calls == {'status': 2, 'energy': 2}
    assert set(data) == {'appliances'}


def test_energy_failure_does_not_fail_the_refresh(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    coord = _coord([studio], c)
    coord._force_next_update = False

    async def status(force):
        return None

    async def energy(now=None, force_cloud=False):
        raise RuntimeError('boom')
    monkeypatch.setattr(coord, '_async_update_status', status)
    monkeypatch.setattr(studio, 'async_update_energy', energy)
    assert 'appliances' in asyncio.run(coord._async_update_data())


def test_options_flow_schema():
    import inspect
    flow = config_flow.PanaSMARTOptionsFlow()
    assert inspect.iscoroutinefunction(flow.async_step_init)
    assert config_flow.PanaSMARTConfigFlow.async_get_options_flow(None).__class__ is \
        config_flow.PanaSMARTOptionsFlow


def test_energy_sensor_reads_library_and_stores_meter_state():
    import json
    from types import SimpleNamespace
    from custom_components.panasmart import sensor as sensor_mod
    c, living = make('02a0b0000003', 'DehumiLiving')
    t = datetime(2026, 12, 19, 10, 0)
    living.energy.update_counter(7469, t)
    living.energy.update_counter(7472, t + timedelta(minutes=1))
    coord = SimpleNamespace(data={'appliances': {living.get_id(): living}},
                            last_update_success=True,
                            async_add_listener=lambda *a, **k: (lambda: None))
    ent = sensor_mod.PanasonicEnergyMeterSensor(coord, living)
    assert ent.native_value == living.get_energy_kwh()
    assert ent.available
    assert ent.extra_state_attributes['source'] == 'local'
    stored = json.loads(json.dumps(ent.extra_restore_state_data.as_dict()))
    assert stored['native_value'] == living.get_energy_kwh()
    state = stored[sensor_mod.METER_STATE_KEY]
    assert state['counter'] == 7472
    c2, again = make('02a0b0000003', 'DehumiLiving')
    assert again.restore_energy(stored['native_value'], state)
    again.energy.update_counter(7480, t + timedelta(hours=2))
    assert again.get_energy_kwh() == round(living.get_energy_kwh() + 0.8, 3)


def test_maintain_local_rescans_only_every_ten_minutes(monkeypatch):
    c, studio = make('02a0b0000001', 'DehumiStudio')
    api = FakeApi([studio], c)
    calls = []

    async def resolve(arp=None, initial=False):
        calls.append(initial)
    monkeypatch.setattr(api, 'async_resolve_local', resolve)
    assert not asyncio.run(api.async_maintain_local())   # local not set up
    asyncio.run(api.async_setup_local('', arp={}))
    api._last_local_scan = __import__('time').monotonic()
    assert not asyncio.run(api.async_maintain_local())
    api._last_local_scan -= libapi.LOCAL_RESCAN_SECONDS + 1
    assert asyncio.run(api.async_maintain_local())
    assert calls == [True, False]


def test_entities_follow_has_entity_name_convention():
    from types import SimpleNamespace
    from custom_components.panasmart import (
        sensor as sensor_mod, binary_sensor as bs_mod, humidifier as hum_mod, fan as fan_mod)
    c, living = make('02a0b0000003', 'DehumiLiving')
    coord = SimpleNamespace(data={'appliances': {living.get_id(): living}},
                            last_update_success=True,
                            async_add_listener=lambda *a, **k: (lambda: None))
    energy = sensor_mod.PanasonicEnergyMeterSensor(coord, living)
    assert energy.has_entity_name and energy.name == 'Energy'
    for cls in (hum_mod.PanasonicDehumidifier, fan_mod.PanasonicDehumidifierFan,
                sensor_mod.PanasonicClimateSensor, bs_mod.PanasonicBinarySensor):
        assert cls._attr_has_entity_name
