"""Captured module answers and a fake Wi-Fi module for the integration tests.

The library's own tests live in jrywu/pypanasmart; these copies keep the
Home Assistant tests independent of that repository's test layout.
"""
from pypanasmart import local

# Workbench CS-UJ REGISTER answer (Dec 19).
WORKBENCH = ('6A0000040003000150616E61736F6E696300554A2D32343436304131300080000381001F82003F'
             '83101E04F73C8500038800038B05A08C05A08F003F9100FF9200031500FF9700039A00039B0003'
             '9E00039F000F21F73C22FFFF2300FF2400FF2700FFA800FF2900FF2F')

# LivingRoom AC read-all at 05:32Z Dec 19 (filter alert on).
LIVING_AC_ALL = ('4F00080000000100000200030300180400170500000800010B00000C00000F0000110000'
                 '1200011500001700001A00001B00001E00011F00002100152200482300002400002700'
                 '072857B3290000D6')


def body(hexstr):
    return f'<RetSaanetValue>{hexstr}</RetSaanetValue>'


def reg(hexstr):
    return local.parse_register(local.parse_reply(body(hexstr)))


class FakeModule:
    def __init__(self, states, register=None):
        self.states = dict(states)
        self.writes = []
        self.failures = 0
        self.host = '192.168.21.193'
        self._register = register

    async def read_all(self, max_age=2.0):
        return dict(self.states)

    async def write(self, device_type, code, value, **kw):
        self.writes.append((device_type, code, value))
        self.states[code] = value
        return True

    async def register(self):
        return self._register
