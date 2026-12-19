"""Local LAN access to Panasonic Taiwan Wi-Fi modules (CZ-T006/T007, built-in PIOT).

The module serves TaiSEIA frames wrapped in a UPnP-style SOAP call on TCP 57223,
with no authentication:

    POST /SmartHome/Control
    SOAPACTION: "urn:schemas-upnp-org:service:SwitchPower:1#SetSaanet"
    <NewSaanetValue>HEX</NewSaanetValue>   ->   <RetSaanetValue>HEX</RetSaanetValue>

A request frame is 6 bytes: length (6), device type, service, value high,
value low, XOR of the bytes before it. A write sets bit 7 of the service.
Reading all states is device type 0, service 0x08, value 0xFFFF.

The module's HTTP server ends header lines with a bare LF and serves one
request at a time, so this file speaks HTTP over a plain asyncio stream
and spaces requests to one module.

The pure functions (frame building and reply parsing) import nothing from
Home Assistant or aiohttp, so they can be tested on their own.
"""
import asyncio
import ipaddress
import logging
import socket
import struct
import re
import time

_LOGGER = logging.getLogger(__name__)

LOCAL_PORT = 57223
CONTROL_PATH = '/SmartHome/Control'
SOAP_ACTION = '"urn:schemas-upnp-org:service:SwitchPower:1#SetSaanet"'

SERVICE_READ_ALL = 0x08
SERVICE_REGISTER = 0x00
SERVICE_LIST = 0x07
WRITE_FLAG = 0x80
UNSUPPORTED_SERVICE = 0x7F
REFUSED = 'FFFFFFFFFFFF'

CONNECT_TIMEOUT = 2.0
REPLY_TIMEOUT = 3.0
# Gap between two requests to one module, and after a write.
REQUEST_GAP = 0.3
WRITE_GAP = 0.15
# A read-all answer is reused for this long, so the several status calls
# of one appliance update cost one request.
READ_ALL_CACHE_SECONDS = 2.0
# Wait before reading a written value back.
VERIFY_DELAY = 1.5
MAX_RESPONSE = 16384

_RET_RE = re.compile(r'<RetSaanetValue>\s*([0-9A-Fa-f]*)\s*</RetSaanetValue>')


class LocalError(Exception):
    """The module could not be reached or gave no usable answer."""


class LocalRefused(LocalError):
    """The module answered but refused or does not support the request."""


# ---- pure functions --------------------------------------------------------

def checksum(data: bytes) -> int:
    """XOR of all bytes."""
    value = 0
    for byte in data:
        value ^= byte
    return value


def make_frame(device_type: int, service: int, value: int, write: bool = False) -> bytes:
    """Build a 6-byte TaiSEIA request frame."""
    if write:
        service |= WRITE_FLAG
    if not 0 <= value <= 0xFFFF:
        raise ValueError(f'value {value} does not fit in 16 bits')
    if not 0 <= device_type <= 0xFF or not 0 <= service <= 0xFF:
        raise ValueError('device type and service must fit in a byte')
    body = bytes([6, device_type, service, (value >> 8) & 0xFF, value & 0xFF])
    return body + bytes([checksum(body)])


def read_all_frame() -> bytes:
    """The frame that asks the module for every state: 060008FFFF0E."""
    return make_frame(0, SERVICE_READ_ALL, 0xFFFF)


def soap_body(frame: bytes) -> str:
    """Wrap a frame in the SetSaanet SOAP envelope."""
    return ('<?xml version="1.0"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
            '<s:Body>'
            '<u:SetSaanet xmlns:u="urn:schemas-upnp-org:service:SwitchPower:1">'
            f'<NewSaanetValue>{frame.hex().upper()}</NewSaanetValue>'
            '</u:SetSaanet></s:Body></s:Envelope>')


def build_request(host: str, frame: bytes) -> bytes:
    """Build the whole HTTP request for one frame."""
    body = soap_body(frame).encode()
    head = (f'POST {CONTROL_PATH} HTTP/1.1\r\n'
            f'Host: {host}:{LOCAL_PORT}\r\n'
            'Content-Type: text/xml; charset="utf-8"\r\n'
            f'SOAPACTION: {SOAP_ACTION}\r\n'
            f'Content-Length: {len(body)}\r\n'
            'Connection: close\r\n\r\n')
    return head.encode() + body


def _split_head(raw: bytes):
    """Split at the first blank line, whichever line end it uses.
    Returns (head, body), or None when the headers aren't complete."""
    found = [(raw.find(sep), sep) for sep in (b'\r\n\r\n', b'\n\n')]
    found = [(idx, sep) for idx, sep in found if idx >= 0]
    if not found:
        return None
    idx, sep = min(found)
    return raw[:idx], raw[idx + len(sep):]


def response_complete(raw: bytes) -> bool:
    """True once raw holds a whole HTTP response with a Content-Length body,
    or a whole SOAP envelope. Without either, the server's close ends it."""
    parts = _split_head(raw)
    if parts is None:
        return False
    head, body = parts[0].lower(), parts[1]
    match = re.search(rb'content-length:\s*(\d+)', head)
    if match:
        return len(body) >= int(match.group(1))
    return b'</s:envelope>' in body.lower()


def split_http(raw: bytes):
    """Split a raw HTTP response into (status, body). Accepts LF or CRLF line ends
    and chunked bodies. Returns (None, b'') when it isn't HTTP."""
    parts = _split_head(raw)
    if parts is None:
        return None, b''
    head, body = parts
    lines = head.replace(b'\r\n', b'\n').split(b'\n')
    parts = lines[0].split()
    if len(parts) < 2 or not parts[0].startswith(b'HTTP/'):
        return None, b''
    try:
        status = int(parts[1])
    except ValueError:
        return None, b''
    headers = {}
    for line in lines[1:]:
        if b':' in line:
            key, val = line.split(b':', 1)
            headers[key.strip().lower()] = val.strip()
    if headers.get(b'transfer-encoding', b'').lower() == b'chunked':
        body = _dechunk(body)
    elif b'content-length' in headers:
        try:
            body = body[:int(headers[b'content-length'])]
        except ValueError:
            pass
    return status, body


def _dechunk(data: bytes) -> bytes:
    out = b''
    while data:
        line, _, rest = data.partition(b'\n')
        try:
            size = int(line.strip().split(b';')[0], 16)
        except ValueError:
            break
        if size == 0:
            break
        out += rest[:size]
        data = rest[size:].lstrip(b'\r\n')
    return out


def parse_reply(body) -> bytes:
    """Return the answer frame from a SOAP reply body.

    Raises LocalRefused when the module refused or doesn't support the request,
    and LocalError when the reply holds no valid frame."""
    if isinstance(body, bytes):
        body = body.decode('utf-8', 'replace')
    match = _RET_RE.search(body)
    if not match:
        raise LocalError('reply has no RetSaanetValue')
    text = match.group(1).upper()
    if text == REFUSED:
        raise LocalRefused('module refused the request')
    if len(text) % 2 or len(text) < 6:
        raise LocalError(f'bad RetSaanetValue {text!r}')
    raw = bytes.fromhex(text)
    if raw[0] != len(raw):
        raise LocalError(f'length byte {raw[0]} != {len(raw)}')
    if checksum(raw[:-1]) != raw[-1]:
        raise LocalError('checksum mismatch')
    if raw[2] & 0x7F == UNSUPPORTED_SERVICE:
        raise LocalRefused('service not supported by the module')
    return raw


def parse_all_states(raw: bytes) -> dict:
    """Turn a read-all answer into {code: value}. Codes with bit 7 set are skipped."""
    states = {}
    end = len(raw) - 1  # the checksum
    i = 3
    while i + 3 <= end:
        code = raw[i]
        if not code & 0x80:
            states[code] = (raw[i + 1] << 8) | raw[i + 2]
        i += 3
    return states


def parse_services(data: bytes) -> dict:
    """Service triples [R/W+code, hi, lo] -> {code: {'writable', 'hi', 'lo',
    'value'}}. For an enum, value's set bits are the allowed values; for a
    number, hi and lo are the minimum and maximum."""
    services = {}
    for i in range(0, len(data) - 2, 3):
        code = data[i]
        hi, lo = data[i + 1], data[i + 2]
        services[code & 0x7F] = {
            'writable': bool(code & WRITE_FLAG),
            'hi': hi, 'lo': lo, 'value': (hi << 8) | lo,
        }
    return services


def parse_register(raw: bytes) -> dict:
    """Decode a REGISTER answer (TaiSEIA 101): class, SAAnet version, baud
    code, device type, brand, model and the supported services."""
    if len(raw) < 11:
        raise LocalError('register answer too short')
    info = {
        'class_id': raw[2],
        'saanet_version': f'{raw[3]}.{raw[4]}',
        'baudrate_code': raw[5],
        'device_type': (raw[6] << 8) | raw[7],
    }
    body = raw[8:-1]
    texts = []
    for _ in range(2):
        end = body.find(b'\x00')
        if end < 0:
            raise LocalError('register answer has no brand/model terminator')
        texts.append(body[:end].decode('ascii', 'replace'))
        body = body[end + 1:]
    info['brand'], info['model'] = texts
    info['services'] = parse_services(body)
    return info


def enum_values(service: dict) -> list:
    """Allowed values of an enum service, from its bit mask."""
    return [bit for bit in range(16) if service['value'] >> bit & 1]


def device_type_of(raw: bytes) -> int:
    """The device type byte of an answer frame."""
    return raw[1]


def mac_from_gwid(gwid) -> str:
    """Normalise a GWID that is a MAC address to 12 lowercase hex digits, else ''."""
    if not gwid:
        return ''
    text = re.sub(r'[^0-9A-Fa-f]', '', str(gwid))
    if len(text) == 12 and len(str(gwid)) in (12, 17):
        return text.lower()
    return ''


def parse_arp_table(text: str) -> dict:
    """Turn /proc/net/arp into {mac (12 lowercase hex digits): ip}."""
    table = {}
    for line in text.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 4 and cols[3] != '00:00:00:00:00:00':
            mac = mac_from_gwid(cols[3])
            if mac:
                table[mac] = cols[0]
    return table


def read_arp_table(path: str = '/proc/net/arp') -> dict:
    """Read the host's ARP table (blocking; run it in an executor)."""
    try:
        with open(path, encoding='ascii', errors='replace') as file:
            return parse_arp_table(file.read())
    except OSError:
        return {}


def parse_device_xml(text) -> dict:
    """Pick the useful fields from /device.xml."""
    if isinstance(text, bytes):
        text = text.decode('utf-8', 'replace')
    info = {}
    for tag in ('deviceType', 'friendlyName', 'manufacturer', 'modelName',
                'modelNumber', 'modelDescription', 'UDN'):
        match = re.search(rf'<{tag}>(.*?)</{tag}>', text, re.S)
        if match:
            info[tag] = match.group(1).strip()
    udn = info.get('UDN', '')
    if '-' in udn:
        info['mac'] = mac_from_gwid(udn.rsplit('-', 1)[1])
    return info


def parse_route_table(text, max_hosts=1024) -> list:
    """Directly connected IPv4 networks from /proc/net/route text, skipping
    loopback, docker/hassio bridges and anything larger than max_hosts."""
    networks = []
    for line in (text or '').splitlines()[1:]:
        parts = line.split()
        if len(parts) < 8:
            continue
        iface, dest, gateway, mask = parts[0], parts[1], parts[2], parts[7]
        if gateway != '00000000' or dest == '00000000':
            continue
        if iface == 'lo' or iface.startswith(('docker', 'hassio', 'veth', 'br-')):
            continue
        try:
            net = ipaddress.ip_network(
                (socket.inet_ntoa(struct.pack('<I', int(dest, 16))),
                 socket.inet_ntoa(struct.pack('<I', int(mask, 16)))), strict=False)
        except (ValueError, OSError):
            continue
        if net.num_addresses <= max_hosts and str(net) not in networks:
            networks.append(str(net))
    return networks


def read_local_networks(path: str = '/proc/net/route') -> list:
    """The host's directly connected networks (blocking; use an executor)."""
    try:
        with open(path, encoding='ascii', errors='replace') as handle:
            return parse_route_table(handle.read())
    except OSError:
        return []


async def port_open(host: str, port: int = LOCAL_PORT, timeout: float = 0.6) -> bool:
    """True when host accepts a TCP connection on port."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return True


async def scan_networks(networks, port: int = LOCAL_PORT, concurrency: int = 64,
                        timeout: float = 0.6) -> list:
    """Find Panasonic modules: hosts with port open whose /device.xml
    answers, plus their REGISTER answer when they give one. Read-only.
    Returns [{'host', 'mac', 'xml', 'register'}], sorted by address."""
    hosts = []
    for network in networks:
        net = ipaddress.ip_network(network, strict=False)
        hosts.extend(str(ip) for ip in net.hosts())
    semaphore = asyncio.Semaphore(concurrency)

    async def probe(host):
        async with semaphore:
            if not await port_open(host, port, timeout):
                return None
        module = LocalModule(host, port)
        try:
            xml = await module.device_xml()
        except LocalError:
            return None
        found = {'host': host, 'mac': xml.get('mac', ''), 'xml': xml,
                 'register': None}
        try:
            found['register'] = await module.register()
        except LocalError as err:
            _LOGGER.debug('%s: no REGISTER answer: %s', host, err)
        return found

    results = await asyncio.gather(*(probe(h) for h in hosts))
    found = [r for r in results if r]
    found.sort(key=lambda r: ipaddress.ip_address(r['host']))
    return found


# ---- async client ----------------------------------------------------------

class LocalModule:
    """One Wi-Fi module on the LAN. Requests to it run one at a time."""

    def __init__(self, host: str, port: int = LOCAL_PORT):
        self.host = host
        self.port = port
        self._lock = asyncio.Lock()
        self._next_request = 0.0
        self._cache = None
        self._cache_time = 0.0
        # Requests that failed in a row; the integration looks the module up
        # again after a few, in case DHCP moved it.
        self.failures = 0

    async def _exchange(self, request: bytes) -> bytes:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), CONNECT_TIMEOUT)
        try:
            writer.write(request)
            await writer.drain()
            return await asyncio.wait_for(self._read_response(reader), REPLY_TIMEOUT)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:  # pylint: disable=broad-except
                pass

    @staticmethod
    async def _read_response(reader) -> bytes:
        """Read until the response is complete or the server closes, so a
        module that keeps the connection open doesn't cost a timeout."""
        raw = b''
        while len(raw) < MAX_RESPONSE:
            chunk = await reader.read(4096)
            if not chunk:
                break
            raw += chunk
            if response_complete(raw):
                break
        return raw

    async def request(self, frame: bytes, gap: float = REQUEST_GAP) -> bytes:
        """Send one frame and return the answer frame."""
        async with self._lock:
            wait = self._next_request - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                raw = await self._exchange(build_request(self.host, frame))
            except (OSError, asyncio.TimeoutError) as err:
                self.failures += 1
                raise LocalError(f'{self.host}:{self.port} {err!r}') from err
            finally:
                self._next_request = time.monotonic() + gap
        status, body = split_http(raw)
        if status is None:
            self.failures += 1
            raise LocalError(f'{self.host}: not an HTTP reply')
        answer = parse_reply(body)
        self.failures = 0
        return answer

    async def read_all(self, max_age: float = READ_ALL_CACHE_SECONDS) -> dict:
        """Every state the module reports, as {code: value}."""
        now = time.monotonic()
        if self._cache is not None and now - self._cache_time < max_age:
            return self._cache
        raw = await self.request(read_all_frame())
        states = parse_all_states(raw)
        self._cache, self._cache_time = states, time.monotonic()
        return states

    async def write(self, device_type: int, code: int, value: int,
                    verify: bool = True, retries: int = 1) -> bool:
        """Set one code. Returns True when the unit took the new value.

        A module can accept a frame and still not pass it on (seen on the
        built-in PIOT-V2), so the value is read back and the frame is sent
        again up to `retries` times. A code the read-all doesn't report
        can't be checked and counts as taken once the module accepts it."""
        frame = make_frame(device_type, code, value, write=True)
        for attempt in range(retries + 1):
            await self.request(frame, gap=max(WRITE_GAP, REQUEST_GAP))
            self._cache = None
            if not verify:
                return True
            await asyncio.sleep(VERIFY_DELAY)
            try:
                states = await self.read_all(max_age=0)
            except LocalError as err:
                # The module accepted the frame; don't let a failed read-back
                # send the command a second time through the cloud.
                _LOGGER.debug('%s: could not read back code 0x%02X: %s', self.host, code, err)
                return True
            if code not in states or states[code] == value:
                return True
            _LOGGER.debug('%s: code 0x%02X is %s after writing %s (attempt %d)',
                          self.host, code, states[code], value, attempt + 1)
        return False

    async def register(self) -> dict:
        """Ask the module what it is and which services it supports."""
        raw = await self.request(make_frame(0, SERVICE_REGISTER, 0xFFFF))
        return parse_register(raw)

    async def device_xml(self) -> dict:
        """GET /device.xml and return its fields."""
        request = (f'GET /device.xml HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n'
                   'Connection: close\r\n\r\n').encode()
        async with self._lock:
            try:
                raw = await self._exchange(request)
            except (OSError, asyncio.TimeoutError) as err:
                raise LocalError(f'{self.host}:{self.port} {err!r}') from err
        status, body = split_http(raw)
        if status != 200:
            raise LocalError(f'{self.host}: device.xml HTTP {status}')
        return parse_device_xml(body)


def parse_local_hosts(text) -> dict:
    """Parse 'name or GWID = IP' entries split by commas or new lines.
    Returns {key: ip} with keys as typed."""
    hosts = {}
    for item in (text or '').replace('\n', ',').split(','):
        if '=' in item:
            key, ip = item.split('=', 1)
            if key.strip() and ip.strip():
                hosts[key.strip()] = ip.strip()
    return hosts
