"""Edge cases of the LAN path in panasonic_iot_tw_api (no Home Assistant needed).

The fake module below speaks the same HTTP as the real one (bare LF headers)
and can be told to drop writes, stall, keep the connection open, and so on.
"""
import asyncio
import pathlib
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / 'custom_components/panasonic_smart_app'))

from panasonic_iot_tw_api import local  # noqa: E402
from panasonic_iot_tw_api import core as core_mod  # noqa: E402
from panasonic_iot_tw_api.core import core, DEHUMIDIFIER_COMMAND_LIST, UJ_COMMAND_LIST  # noqa: E402
from panasonic_iot_tw_api.PanasonicAppliance import PanasonicAppliance  # noqa: E402

AC_STATES = {0x00: 0, 0x01: 3, 0x02: 0, 0x03: 25, 0x04: 23, 0x0F: 0, 0x21: 21, 0x28: 601}
DEHUMI_STATES = {0x00: 1, 0x01: 0, 0x04: 3, 0x07: 59, 0x09: 0, 0x0A: 0, 0x0E: 0, 0x18: 1}


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(local, 'VERIFY_DELAY', 0)
    monkeypatch.setattr(local, 'REQUEST_GAP', 0)
    monkeypatch.setattr(local, 'WRITE_GAP', 0)
    monkeypatch.setattr(local, 'REPLY_TIMEOUT', 0.5)
    monkeypatch.setattr(local, 'CONNECT_TIMEOUT', 0.5)


def state_frame(states, device_type=0):
    body = bytes([0, device_type, 0x08])
    for code, value in states.items():
        body += bytes([code, value >> 8, value & 0xFF])
    body = bytes([len(body) + 1]) + body[1:]
    return (body + bytes([local.checksum(body)])).hex().upper()


class FakeModule:
    """A fake Wi-Fi module on 127.0.0.1."""

    def __init__(self, states, mode='normal', drop_writes=0, keep_open=False):
        self.states = dict(states)
        self.mode = mode
        self.drop_writes = drop_writes
        self.keep_open = keep_open
        self.requests = []
        self.times = []
        self.server = None

    async def handle(self, reader, writer):
        data = b''
        while b'</s:Envelope>' not in data and b'\r\n\r\n' not in data[-4:]:
            chunk = await reader.read(4096)
            if not chunk:
                break
            data += chunk
            if data.startswith(b'GET'):
                break
        self.requests.append(data.decode())
        self.times.append(time.monotonic())
        if self.mode == 'stall':
            await asyncio.sleep(5)
            return
        if self.mode == 'garbage':
            writer.write(b'hello there')
        elif self.mode == 'http500':
            writer.write(b'HTTP/1.1 500 Internal Server Error\nContent-Length: 0\n\n')
        else:
            text = data.decode()
            if text.startswith('GET /device.xml'):
                body = (b'<root><device><modelName>CZ-T006</modelName>'
                        b'<UDN>uuid:00000000-0000-4000-8000-02A0B0000001</UDN></device></root>')
            else:
                frame = text.split('<NewSaanetValue>')[1][:12]
                raw = bytes.fromhex(frame)
                if self.mode == 'refuse':
                    ret = 'FFFFFFFFFFFF'
                elif frame == '060008FFFF0E':
                    ret = state_frame(self.states)
                else:
                    code, value = raw[2] & 0x7F, (raw[3] << 8) | raw[4]
                    if self.drop_writes > 0:
                        self.drop_writes -= 1
                    else:
                        self.states[code] = value
                    ret = frame        # the module echoes a write
                body = f'<s:Envelope><RetSaanetValue>{ret}</RetSaanetValue></s:Envelope>'.encode()
            if self.mode == 'chunked':
                writer.write(b'HTTP/1.1 200 OK\nTransfer-Encoding: chunked\n\n'
                             + b'%x\r\n' % len(body) + body + b'\r\n0\r\n\r\n')
            else:
                writer.write(b'HTTP/1.1 200 OK\nContent-Type: text/xml\nContent-Length: %d\n\n' % len(body) + body)
        await writer.drain()
        if self.keep_open:
            await asyncio.sleep(3)
        writer.close()

    async def __aenter__(self):
        self.server = await asyncio.start_server(self.handle, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()

    def module(self):
        return local.LocalModule('127.0.0.1', self.port)


def run(coro):
    return asyncio.run(coro)


# ---- frames -----------------------------------------------------------------

def test_make_frame_rejects_out_of_range():
    for bad in (-1, 0x10000):
        with pytest.raises(ValueError):
            local.make_frame(1, 3, bad)
    with pytest.raises(ValueError):
        local.make_frame(256, 3, 1)
    assert local.make_frame(1, 0x0C, 1440, write=True).hex().upper() == '06018C05A02E'


def test_parse_reply_bad_length_and_short():
    good = bytes([6, 4, 0x80, 0, 1])
    frame = good + bytes([local.checksum(good)])
    assert local.parse_reply(f'<RetSaanetValue>{frame.hex()}</RetSaanetValue>') == frame
    wrong_len = bytes([7, 4, 0x80, 0, 1])
    with pytest.raises(local.LocalError):
        local.parse_reply(f'<RetSaanetValue>{(wrong_len + bytes([local.checksum(wrong_len)])).hex()}</RetSaanetValue>')
    with pytest.raises(local.LocalError):
        local.parse_reply('<RetSaanetValue>06</RetSaanetValue>')
    with pytest.raises(local.LocalError):
        local.parse_reply('<RetSaanetValue>0600080</RetSaanetValue>')   # odd length


def test_parse_all_states_skips_flagged_and_partial():
    body = bytes([0, 0, 0x08, 0x00, 0, 1, 0x87, 0, 9, 0x07, 0, 57])
    raw = bytes([len(body) + 1]) + body[1:]
    raw += bytes([local.checksum(raw)])
    assert local.parse_all_states(raw) == {0x00: 1, 0x07: 57}


def test_response_complete():
    assert not local.response_complete(b'HTTP/1.1 200 OK\nContent-Length: 10\n\n12345')
    assert local.response_complete(b'HTTP/1.1 200 OK\nContent-Length: 5\n\n12345')
    assert local.response_complete(b'HTTP/1.1 200 OK\n\n<s:Envelope></s:Envelope>')
    assert not local.response_complete(b'HTTP/1.1 200 OK\nContent-Le')


# ---- transport ----------------------------------------------------------------

def test_connection_refused_counts_failures():
    async def go():
        async with FakeModule(DEHUMI_STATES) as fake:
            port = fake.port
        module = local.LocalModule('127.0.0.1', port)     # server is gone now
        for expected in (1, 2):
            with pytest.raises(local.LocalError):
                await module.read_all()
            assert module.failures == expected
    run(go())


def test_stalled_module_times_out():
    async def go():
        async with FakeModule(DEHUMI_STATES, mode='stall') as fake:
            module = fake.module()
            start = time.monotonic()
            with pytest.raises(local.LocalError):
                await module.read_all()
            assert time.monotonic() - start < 2
            assert module.failures == 1
    run(go())


def test_keep_alive_module_does_not_cost_a_timeout():
    async def go():
        async with FakeModule(DEHUMI_STATES, keep_open=True) as fake:
            start = time.monotonic()
            states = await fake.module().read_all()
            assert states[0x07] == 59
            assert time.monotonic() - start < 0.4
    run(go())


@pytest.mark.parametrize('mode', ['garbage', 'http500'])
def test_non_answers_raise(mode):
    async def go():
        async with FakeModule(DEHUMI_STATES, mode=mode) as fake:
            with pytest.raises(local.LocalError):
                await fake.module().read_all()
    run(go())


def test_chunked_reply():
    async def go():
        async with FakeModule(AC_STATES, mode='chunked') as fake:
            assert (await fake.module().read_all())[0x28] == 601
    run(go())


def test_refused_read_is_not_a_transport_failure():
    async def go():
        async with FakeModule(DEHUMI_STATES, mode='refuse') as fake:
            module = fake.module()
            with pytest.raises(local.LocalRefused):
                await module.read_all()
            assert module.failures == 0
    run(go())


def test_requests_are_spaced(monkeypatch):
    monkeypatch.setattr(local, 'REQUEST_GAP', 0.2)

    async def go():
        async with FakeModule(DEHUMI_STATES) as fake:
            module = fake.module()
            await asyncio.gather(module.read_all(max_age=0), module.read_all(max_age=0))
            assert len(fake.times) == 2
            assert fake.times[1] - fake.times[0] >= 0.18
    run(go())


def test_device_xml():
    async def go():
        async with FakeModule(DEHUMI_STATES) as fake:
            info = await fake.module().device_xml()
            assert info['modelName'] == 'CZ-T006' and info['mac'] == '02a0b0000001'
    run(go())


# ---- writes ---------------------------------------------------------------------

def test_write_taken_first_time_and_cache_cleared():
    async def go():
        async with FakeModule(DEHUMI_STATES) as fake:
            module = fake.module()
            assert (await module.read_all())[0x00] == 1
            assert await module.write(4, 0x00, 0) is True
            assert (await module.read_all())[0x00] == 0     # not the cached 1
            assert '060480000082' in fake.requests[1]
    run(go())


def test_write_dropped_once_is_resent():
    async def go():
        async with FakeModule(DEHUMI_STATES, drop_writes=1) as fake:
            assert await fake.module().write(4, 0x00, 0) is True
            assert sum('060480000082' in r for r in fake.requests) == 2
    run(go())


def test_write_never_taken_returns_false():
    async def go():
        async with FakeModule(DEHUMI_STATES, drop_writes=99) as fake:
            assert await fake.module().write(4, 0x00, 0, retries=2) is False
            assert sum('060480000082' in r for r in fake.requests) == 3
    run(go())


def test_write_of_unreported_code_counts_as_taken():
    async def go():
        async with FakeModule(DEHUMI_STATES, drop_writes=99) as fake:
            assert await fake.module().write(4, 0x55, 2) is True     # on-timer isn't in read-all
    run(go())


def test_write_refused_raises():
    async def go():
        async with FakeModule(DEHUMI_STATES, mode='refuse') as fake:
            with pytest.raises(local.LocalRefused):
                await fake.module().write(4, 0x00, 1)
    run(go())


def test_failed_read_back_does_not_report_failure(monkeypatch):
    async def go():
        async with FakeModule(DEHUMI_STATES) as fake:
            module = fake.module()

            async def broken(max_age=0):
                raise local.LocalError('gone')
            monkeypatch.setattr(module, 'read_all', broken)
            assert await module.write(4, 0x00, 0) is True
    run(go())


# ---- core: local first, cloud as fallback ---------------------------------------

DEHUMI_DEVICE = {'DeviceID': 1, 'DeviceType': 4, 'NickName': 'DehumiStudio', 'AreaID': 1,
                 'ModelType': 'NNW-L', 'Model': 'F-Y24EX', 'GWID': '02a0b0000001',
                 'auth': 'x', 'CommandList': DEHUMIDIFIER_COMMAND_LIST}
AC_DEVICE = {'DeviceID': 1, 'DeviceType': 1, 'NickName': 'Workbench', 'AreaID': 1,
             'ModelType': 'UJ', 'Model': 'CS-UJ22BA2', 'GWID': '02a0b0000002',
             'auth': 'x', 'CommandList': UJ_COMMAND_LIST}


class CloudSpy:
    """Stands in for the cloud: records calls and answers like DeviceGetInfo."""

    def __init__(self, states):
        self.states = states
        self.status_calls = []
        self.control_calls = []

    def install(self, c, monkeypatch):
        async def token():
            return True

        async def fetch(method, endpoint, headers, data=None, retries=3, **kw):
            if 'DeviceGetInfo' in endpoint:
                codes = [int(x['CommandType'], 16) for x in data[0]['CommandTypes']]
                self.status_calls.append(codes)
                return {'status': 'success', 'devices': [{'Info': [
                    {'CommandType': hex(code), 'status': str(self.states.get(code, 0))} for code in codes]}]}
            self.control_calls.append(endpoint)
            return {'status': 'success'}
        c.headers = {}
        monkeypatch.setattr(c, 'check_access_token', token)
        monkeypatch.setattr(c, 'fetch', fetch)


def test_core_status_local_with_optional_code(monkeypatch):
    async def go():
        async with FakeModule(DEHUMI_STATES) as fake:
            c = core()
            cloud = CloudSpy(DEHUMI_STATES)
            cloud.install(c, monkeypatch)
            c.local_modules['02a0b0000001'] = fake.module()
            info = await c.device_status(DEHUMI_DEVICE, [0x50, 0, 1, 7, 0xA, 4])
            assert [i['status'] for i in info] == [None, '1', '0', '59', '0', '3']
            assert cloud.status_calls == []
    run(go())


def test_core_status_missing_code_uses_cloud(monkeypatch):
    async def go():
        async with FakeModule({0x00: 1}) as fake:
            c = core()
            cloud = CloudSpy(DEHUMI_STATES)
            cloud.install(c, monkeypatch)
            c.local_modules['02a0b0000001'] = fake.module()
            info = await c.device_status(DEHUMI_DEVICE, [0, 7])
            assert info[1]['status'] == '59'
            assert cloud.status_calls == [[0, 7]]
    run(go())


def test_core_status_unreachable_module_uses_cloud(monkeypatch):
    async def go():
        c = core()
        cloud = CloudSpy(DEHUMI_STATES)
        cloud.install(c, monkeypatch)
        c.set_local_host('02a0b0000001', '127.0.0.1')     # nothing listens on 57223
        c.local_modules['02a0b0000001'].port = 1
        info = await c.device_status(DEHUMI_DEVICE, [0])
        assert info[0]['status'] == '1' and cloud.status_calls == [[0]]
    run(go())


def test_core_control_local_then_cloud(monkeypatch):
    async def go():
        async with FakeModule(DEHUMI_STATES, drop_writes=99) as fake:
            c = core()
            cloud = CloudSpy(DEHUMI_STATES)
            cloud.install(c, monkeypatch)
            c.local_modules['02a0b0000001'] = fake.module()
            # never taken locally: falls back to the cloud with the 0x80 write code
            assert await c.device_control(DEHUMI_DEVICE, 0, 0) is True
            assert len(cloud.control_calls) == 1 and 'commandType=0x80' in cloud.control_calls[0]
            fake.drop_writes = 0
            assert await c.device_control(DEHUMI_DEVICE, 0, 0) is True
            assert len(cloud.control_calls) == 1       # local took it
    run(go())


def test_core_control_bad_value_uses_cloud(monkeypatch):
    async def go():
        async with FakeModule(DEHUMI_STATES) as fake:
            c = core()
            cloud = CloudSpy(DEHUMI_STATES)
            cloud.install(c, monkeypatch)
            c.local_modules['02a0b0000001'] = fake.module()
            await c.device_control(DEHUMI_DEVICE, 3, 'warm')
            assert len(cloud.control_calls) == 1
    run(go())


def test_set_local_host_none_turns_it_off():
    c = core()
    c.set_local_host('abc', '10.0.0.1')
    assert c.get_local_module({'GWID': 'abc'}).host == '10.0.0.1'
    c.set_local_host('abc', None)
    assert c.get_local_module({'GWID': 'abc'}) is None


# ---- appliance through the LAN ------------------------------------------------

def test_ac_update_and_setpoint_over_lan(monkeypatch):
    async def go():
        async with FakeModule(AC_STATES) as fake:
            c = core()
            cloud = CloudSpy(AC_STATES)
            cloud.install(c, monkeypatch)
            c.local_modules['02a0b0000002'] = fake.module()
            ac = PanasonicAppliance(AC_DEVICE, c)
            assert await ac.async_update() is True
            status = ac.get_status()
            assert status['power'] == 'off' and status['target_temperature'] == 25
            assert status['inside_temperature'] == 23 and status['outside_temperature'] == 21
            await ac.set_target_temperature(27)
            assert fake.states[0x03] == 27 and ac.get_target_temperature() == 27
            assert cloud.status_calls == [] and cloud.control_calls == []
            assert ac.get_connection() == 'local'
    run(go())


def test_dehumidifier_power_over_lan(monkeypatch):
    async def go():
        async with FakeModule(DEHUMI_STATES) as fake:
            c = core()
            cloud = CloudSpy(DEHUMI_STATES)
            cloud.install(c, monkeypatch)
            c.local_modules['02a0b0000001'] = fake.module()
            d = PanasonicAppliance(DEHUMI_DEVICE, c)
            assert await d.power_off() == 'off'
            assert fake.states[0x00] == 0 and cloud.control_calls == []
            await d.set_target_humidity(60)
            assert fake.states[0x04] == 4
    run(go())


def test_split_http_bare_lf_head_with_crlf_chunks():
    """Regression: a CRLF blank line inside a chunked body must not be taken for
    the end of bare-LF headers."""
    body = b'<s:Envelope><RetSaanetValue>06</RetSaanetValue></s:Envelope>'
    raw = b'HTTP/1.1 200 OK\nTransfer-Encoding: chunked\n\n' + b'%x\r\n' % len(body) + body + b'\r\n0\r\n\r\n'
    assert local.split_http(raw) == (200, body)
