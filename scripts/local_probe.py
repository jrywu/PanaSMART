"""Try the LAN path of panasonic_iot_tw_api on its own, without Home Assistant.

Read-only by default: /device.xml and the read-all frame only.

    python3 scripts/local_probe.py 192.168.21.189 192.168.21.190 ...
    python3 scripts/local_probe.py --core 192.168.21.189      # also via core.device_status()

Writing needs --write TYPE CODE VALUE and a single host, e.g. --write 4 0x18 1.
"""
import argparse
import asyncio
import importlib.util
import pathlib
import sys

PKG = pathlib.Path(__file__).resolve().parents[1] / 'custom_components/panasonic_smart_app/panasonic_iot_tw_api'

_spec = importlib.util.spec_from_file_location('pn_local', PKG / 'local.py')
local = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(local)

AC_NAMES = {0x00: 'power', 0x01: 'mode', 0x02: 'fan', 0x03: 'setpoint', 0x04: 'indoor',
            0x08: 'nanoeX', 0x0B: 'on timer', 0x0C: 'off timer', 0x0F: 'swing V',
            0x1B: 'ECONAVI', 0x1E: 'buzzer', 0x21: 'outdoor'}
DEHUMI_NAMES = {0x00: 'power', 0x01: 'mode', 0x02: 'off timer', 0x04: 'target idx',
                0x07: 'humidity', 0x09: 'louvre', 0x0A: 'tank full', 0x0D: 'nanoeX',
                0x0E: 'fan', 0x18: 'buzzer', 0x55: 'on timer'}


async def probe(host, use_core):
    module = local.LocalModule(host)
    print(f'== {host}')
    try:
        info = await module.device_xml()
        print('   device.xml:', {k: info.get(k) for k in ('modelName', 'deviceType', 'modelDescription', 'mac')})
    except local.LocalError as err:
        print('   device.xml failed:', err)
    try:
        states = await module.read_all()
    except local.LocalError as err:
        print('   read-all failed:', err)
        return
    names = DEHUMI_NAMES if 0x07 in states and 0x03 not in states else AC_NAMES
    kind = 'dehumidifier' if names is DEHUMI_NAMES else 'air conditioner'
    print(f'   read-all ({kind}, {len(states)} codes):')
    for code, value in sorted(states.items()):
        print(f'     0x{code:02X} {names.get(code, ""):<12} {value}')
    if use_core:
        await via_core(host, 4 if kind == 'dehumidifier' else 1)


async def via_core(host, device_type):
    """Run core.device_status() with only the local path (no cloud login)."""
    sys.path.insert(0, str(PKG.parent))
    from panasonic_iot_tw_api.core import core  # needs aiohttp and aiofiles
    c = core(debug=True)
    device = {'GWID': 'probe', 'NickName': host, 'DeviceType': device_type, 'DeviceID': 1}
    c.set_local_host('probe', host)
    codes = [0x50, 0, 1, 7, 0xA, 4] if device_type == 4 else [0, 1, 4, 0x21, 3, 2, 0xF]
    info = await c._local_status(device, codes)
    print('   core.device_status() local answer:', info)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('hosts', nargs='+')
    parser.add_argument('--core', action='store_true')
    parser.add_argument('--write', nargs=3, metavar=('TYPE', 'CODE', 'VALUE'))
    args = parser.parse_args()
    if args.write:
        if len(args.hosts) != 1:
            parser.error('--write takes exactly one host')
        dtype, code, value = (int(x, 0) for x in args.write)
        module = local.LocalModule(args.hosts[0])
        print('before:', (await module.read_all()).get(code))
        await module.write(dtype, code, value)
        await asyncio.sleep(1)
        print('after: ', (await module.read_all(max_age=0)).get(code))
        return
    for host in args.hosts:
        await probe(host, args.core)


if __name__ == '__main__':
    asyncio.run(main())
