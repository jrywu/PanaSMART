"""REGISTER answers from six real modules (read Dec 19, 2026)."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))

from custom_components.panasonic_smart_app.panasonic_iot_tw_api import local  # noqa: E402

WORKBENCH = ('6A0000040003000150616E61736F6E696300554A2D32343436304131300080000381001F82003F'
             '83101E04F73C8500038800038B05A08C05A08F003F9100FF9200031500FF9700039A00039B0003'
             '9E00039F000F21F73C22FFFF2300FF2400FF2700FFA800FF2900FF2F')
STUDIO_DEHUMI = ('450000040003000450616E61736F6E696300465954572D31333231303131390080000381007F'
                 '82000C84000607000089000F0A00008D00038E000F1200009800039D0000D8')
LIVING_DEHUMI = ('450000040003000450616E61736F6E696300465954572D323631353041303300800003811E59'
                 '82000C84007F0700638900010A00038D00038E000F12FFFF9800039DFFFF8D')


def body(hexstr):
    return f'<RetSaanetValue>{hexstr}</RetSaanetValue>'


def test_register_frame_checksum():
    assert local.make_frame(0, local.SERVICE_REGISTER, 0xFFFF).hex().upper() == '060000FFFF06'
    assert local.make_frame(0, local.SERVICE_LIST, 0xFFFF).hex().upper() == '060007FFFF01'


def test_uj_register_decodes():
    info = local.parse_register(local.parse_reply(body(WORKBENCH)))
    assert info['brand'] == 'Panasonic' and info['model'] == 'UJ-24460A10'
    assert info['device_type'] == 1 and info['saanet_version'] == '4.0'
    s = info['services']
    assert local.enum_values(s[0x01]) == [0, 1, 2, 3, 4]          # modes
    assert local.enum_values(s[0x02]) == [0, 1, 2, 3, 4, 5]       # fan auto + 1..5
    assert (s[0x03]['hi'], s[0x03]['lo']) == (16, 30)             # setpoint range
    assert s[0x0B]['value'] == 1440 and s[0x0B]['writable']
    assert not s[0x04]['writable'] and s[0x28]['writable']        # energy resettable
    assert len(s) == 25


def test_dehumidifier_registers_decode():
    studio = local.parse_register(local.parse_reply(body(STUDIO_DEHUMI)))
    living = local.parse_register(local.parse_reply(body(LIVING_DEHUMI)))
    assert studio['model'] == 'FYTW-13210119' and living['model'] == 'FYTW-26150A03'
    assert studio['device_type'] == living['device_type'] == 4
    assert studio['services'][0x1D]['writable']
    assert local.enum_values(living['services'][0x04]) == list(range(7))
    assert set(studio['services']) == {0, 1, 2, 4, 7, 9, 0x0A, 0x0D, 0x0E, 0x12, 0x18, 0x1D}


ROUTE = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
enp0s18\t00000000\t0114A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0
enp0s18\t0014A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0
enp0s19\t0015A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0
docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
hassio\t00001EAC\t00000000\t0001\t0\t0\t0\t0000FEFF\t0\t0\t0
big\t0000000A\t00000000\t0001\t0\t0\t0\t000000FF\t0\t0\t0
"""


def test_route_table_networks():
    assert local.parse_route_table(ROUTE) == ['192.168.20.0/24', '192.168.21.0/24']


def test_scan_finds_modules(monkeypatch):
    import asyncio

    async def port_open(host, port=local.LOCAL_PORT, timeout=0.6):
        return host in ('192.168.21.189', '192.168.21.5', '192.168.21.190')

    async def device_xml(self):
        if self.host == '192.168.21.5':
            raise local.LocalError('not a module')
        return {'mac': {'192.168.21.189': '02a0b0000001',
                        '192.168.21.190': '02a0b0000002'}[self.host]}

    async def register(self):
        if self.host == '192.168.21.190':
            raise local.LocalRefused('no')
        return local.parse_register(local.parse_reply(body(STUDIO_DEHUMI)))
    monkeypatch.setattr(local, 'port_open', port_open)
    monkeypatch.setattr(local.LocalModule, 'device_xml', device_xml)
    monkeypatch.setattr(local.LocalModule, 'register', register)
    found = asyncio.run(local.scan_networks(['192.168.21.0/24']))
    assert [f['host'] for f in found] == ['192.168.21.189', '192.168.21.190']
    assert found[0]['register']['model'] == 'FYTW-13210119'
    assert found[1]['register'] is None


def test_command_list_from_uj_register_matches_hardcoded_essentials():
    from custom_components.panasonic_smart_app.panasonic_iot_tw_api import catalog
    from custom_components.panasonic_smart_app.panasonic_iot_tw_api.core import core
    from custom_components.panasonic_smart_app.panasonic_iot_tw_api.PanasonicAppliance import (
        PanasonicAppliance)
    reg = local.parse_register(local.parse_reply(body(WORKBENCH)))
    found = {'host': '192.168.21.190', 'mac': '02a0b0000002', 'register': reg}
    dev = catalog.device_from_scan(found)
    assert dev['NickName'] == 'UJ 0002' and dev['GWID'] == '02A0B0000002'
    cmds = {c['CommandType']: c for c in dev['CommandList']['list']}
    assert cmds['0x03']['Parameters'] == [['Min', 16], ['Max', 30]]
    assert cmds['0x02']['Parameters'] == [['Auto', 0], ['Min', 1], ['Max', 5]]
    assert cmds['0x0B']['Parameters'] == [['Min', 0], ['Max', 1440]]
    assert [p[1] for p in cmds['0x01']['Parameters']] == [0, 1, 2, 3, 4]
    a = PanasonicAppliance(dev, core())
    assert a.get_temp_min() == 16 and a.get_temp_max() == 30
    assert a.get_fan_mode_list() == ['auto', '1', '2', '3', '4', '5']
    assert a.get_swing_mode_list()[0] == 'auto'
    assert a.get_operation_mode_list() == ['off', 'cool', 'dry', 'fan', 'auto', 'heat']


def test_command_list_from_dehumidifier_register():
    from custom_components.panasonic_smart_app.panasonic_iot_tw_api import catalog
    from custom_components.panasonic_smart_app.panasonic_iot_tw_api.core import core
    from custom_components.panasonic_smart_app.panasonic_iot_tw_api.PanasonicAppliance import (
        PanasonicAppliance)
    reg = local.parse_register(local.parse_reply(body(LIVING_DEHUMI)))
    dev = catalog.device_from_scan({'host': 'x', 'mac': '02a0b0000003', 'register': reg})
    a = PanasonicAppliance(dev, core())
    assert a.humidity_mode_list[0] == '40%' and a.humidity_mode_list[-1] == '70%'
    assert a.get_fan_mode_list() == ['自動', '弱', '中', '強']
    assert '智慧節能' in a.get_preset_mode_list()


def test_local_only_never_uses_cloud(monkeypatch):
    import asyncio
    from custom_components.panasonic_smart_app.panasonic_iot_tw_api import panasonic_iot_tw_api
    reg = local.parse_register(local.parse_reply(body(LIVING_DEHUMI)))

    async def scan(networks, **kw):
        return [{'host': '192.168.21.194', 'mac': '02a0b0000003', 'xml': {}, 'register': reg}]
    lib = sys.modules['custom_components.panasonic_smart_app.panasonic_iot_tw_api']
    monkeypatch.setattr(lib, 'scan_networks', scan)
    api = panasonic_iot_tw_api()
    apps = asyncio.run(api.async_init_local_only(networks=['192.168.21.0/24'],
                                                 names={'02A0B0000003': 'DehumiLiving'}))
    assert [a.get_name() for a in apps] == ['DehumiLiving']
    assert apps[0].get_local_host() == '192.168.21.194'

    async def no_cloud(*a, **k):
        raise AssertionError('cloud used')
    monkeypatch.setattr(api.core, 'check_access_token', no_cloud)

    async def down(self, max_age=2.0):
        raise local.LocalError('down')
    monkeypatch.setattr(local.LocalModule, 'read_all', down)
    assert asyncio.run(api.core.device_status(apps[0].device, [0x00])) is None
    assert asyncio.run(apps[0].async_update_energy()) is False
