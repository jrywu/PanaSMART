"""Tests for panasonic_iot_tw_api.local, run with: python3 -m pytest tests (no HA needed)."""
import asyncio
import importlib.util
import pathlib

import pytest

_SPEC = importlib.util.spec_from_file_location(
    'local', pathlib.Path(__file__).parents[1] /
    'custom_components/panasonic_smart_app/panasonic_iot_tw_api/local.py')
local = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(local)

# Read-all replies captured from real units on 2026-12-19.
CAPTURED = {
    'DehumiStudio': '2800080000000100060200000400040700390900000A00000D00010E00001200001800011D4E1F5D',
    'DehumiLiving': '28000800000101000002000004000307003A0900000A00000D00010E00001200001800011D1D2B39',
    'Workbench': '4F00080000000100030200000300190400170500000800010B00000C00000F00001100001200001500001700001A00001B00001E00011F000021001522001623001624000027000028025929000026',
    'Studio': '4F00080000000100030200050300180400180500000800010B00000C00000F00001100071200011500001700001A00001B00001E00011F000021001522002323000024000027000728296B29000016',
    'BedRoom': '4F00080000000100030200030300160400190500000800000B00000C00000F00041100051200001500001700001A00001B00011E00011F0000210015220016230016240000270000280F6229000013',
    'LivingRoom': '4F00080000000100030200030300180400190500000800010B00000C00000F00001100001200011500001700001A00001B00001E00011F000021001522004823000024000027000F2857B1290000D1',
}


def reply(hex_value):
    return ('<?xml version="1.0"?><s:Envelope><s:Body><u:SetSaanetResponse>'
            f'<RetSaanetValue>{hex_value}</RetSaanetValue>'
            '</u:SetSaanetResponse></s:Body></s:Envelope>')


def test_frames():
    assert local.read_all_frame().hex().upper() == '060008FFFF0E'
    assert local.make_frame(4, 0x00, 1, write=True).hex().upper() == '060480000183'


def test_soap_and_request():
    req = local.build_request('192.168.21.189', local.read_all_frame()).decode()
    assert req.startswith('POST /SmartHome/Control HTTP/1.1\r\n')
    assert 'SOAPACTION: "urn:schemas-upnp-org:service:SwitchPower:1#SetSaanet"' in req
    assert '<NewSaanetValue>060008FFFF0E</NewSaanetValue>' in req
    body = req.split('\r\n\r\n', 1)[1]
    assert f'Content-Length: {len(body.encode())}' in req


@pytest.mark.parametrize('name', CAPTURED)
def test_captured_replies_parse(name):
    raw = local.parse_reply(reply(CAPTURED[name]))
    states = local.parse_all_states(raw)
    assert 0x00 in states and 0x01 in states


def test_dehumidifier_values():
    s = local.parse_all_states(local.parse_reply(reply(CAPTURED['DehumiStudio'])))
    assert local.device_type_of(local.parse_reply(reply(CAPTURED['DehumiStudio']))) == 0
    assert s[0x00] == 0          # off
    assert s[0x01] == 6          # mode 6 (humidity setting)
    assert s[0x04] == 4          # target index 4 = 60%
    assert s[0x07] == 0x39       # 57 %
    assert s[0x0A] == 0          # tank not full
    assert 0x50 not in s
    s = local.parse_all_states(local.parse_reply(reply(CAPTURED['DehumiLiving'])))
    assert s[0x00] == 1 and s[0x07] == 58


def test_ac_values():
    s = local.parse_all_states(local.parse_reply(reply(CAPTURED['Workbench'])))
    assert s[0x03] == 25         # setpoint
    assert s[0x04] == 23         # indoor
    assert s[0x21] == 0x15       # outdoor 21
    for code in (0x00, 0x01, 0x02, 0x03, 0x04, 0x0F, 0x21):
        assert code in s


def test_refused_unsupported_and_bad():
    with pytest.raises(local.LocalRefused):
        local.parse_reply(reply('FFFFFFFFFFFF'))
    unsupported = bytes([6, 4, 0xFF, 0, 0])
    with pytest.raises(local.LocalRefused):
        local.parse_reply(reply((unsupported + bytes([local.checksum(unsupported)])).hex()))
    with pytest.raises(local.LocalError):
        local.parse_reply(reply('060008FFFF0F'))   # bad checksum
    with pytest.raises(local.LocalError):
        local.parse_reply('<html>nothing</html>')


def test_split_http_bare_lf_and_chunked():
    status, body = local.split_http(b'HTTP/1.1 200 OK\nContent-Length: 5\n\nhello+junk')
    assert (status, body) == (200, b'hello')
    status, body = local.split_http(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n')
    assert (status, body) == (200, b'hello')
    status, body = local.split_http(b'HTTP/1.0 200 OK\n\nuntil close')
    assert body == b'until close'


def test_mac_and_device_xml():
    assert local.mac_from_gwid('02:A0:B0:00:00:01') == '02a0b0000001'
    assert local.mac_from_gwid('02a0b0000001') == '02a0b0000001'
    assert local.mac_from_gwid('aGVsbG8gd29ybGQ=') == ''
    info = local.parse_device_xml('<root><device><modelName>CZ-T006</modelName>'
                                  '<UDN>uuid:00000000-0000-4000-8000-02A0B0000001</UDN></device></root>')
    assert info['modelName'] == 'CZ-T006' and info['mac'] == '02a0b0000001'


def test_module_against_fake_server():
    async def run():
        seen = []

        async def handle(reader, writer):
            data = await reader.read(4096)
            seen.append(data)
            frame = 'FFFFFFFFFFFF' if b'NewSaanetValue>0604' in data else CAPTURED['DehumiStudio']
            body = reply(frame).encode()
            writer.write(b'HTTP/1.1 200 OK\nContent-Type: text/xml\nContent-Length: '
                         + str(len(body)).encode() + b'\n\n' + body)
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        port = server.sockets[0].getsockname()[1]
        module = local.LocalModule('127.0.0.1', port)
        states = await module.read_all()
        assert states[0x07] == 57
        await module.read_all()          # cached: no second request
        assert len(seen) == 1
        with pytest.raises(local.LocalRefused):
            await module.write(4, 0x00, 1)
        server.close()
        await server.wait_closed()

    asyncio.run(run())


def test_write_verify_and_retry(monkeypatch):
    """First write is ignored by the unit, the resend takes."""
    monkeypatch.setattr(local, 'VERIFY_DELAY', 0)
    monkeypatch.setattr(local, 'REQUEST_GAP', 0)
    monkeypatch.setattr(local, 'WRITE_GAP', 0)

    async def run():
        state = {'power': 1, 'writes': 0}

        async def handle(reader, writer):
            data = (await reader.read(4096)).decode()
            if 'NewSaanetValue>060480' in data:
                state['writes'] += 1
                if state['writes'] >= 2:      # the first write is dropped
                    state['power'] = int(data.split('NewSaanetValue>')[1][8:10], 16)
                ret = data.split('NewSaanetValue>')[1][:12]
            else:
                raw = bytes([10, 4, 0x08, 0x00, 0x00, state['power'], 0x07, 0x00, 0x39])
                ret = (raw + bytes([local.checksum(raw)])).hex()
            body = f'<RetSaanetValue>{ret}</RetSaanetValue>'.encode()
            writer.write(b'HTTP/1.1 200 OK\nContent-Length: %d\n\n' % len(body) + body)
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, '127.0.0.1', 0)
        module = local.LocalModule('127.0.0.1', server.sockets[0].getsockname()[1])
        assert await module.write(4, 0x00, 0) is True
        assert state['writes'] == 2 and state['power'] == 0
        state['writes'] = -10                  # now every write is dropped
        assert await module.write(4, 0x00, 1) is False
        server.close()
        await server.wait_closed()

    asyncio.run(run())
