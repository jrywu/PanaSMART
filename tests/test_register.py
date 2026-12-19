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
