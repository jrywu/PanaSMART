"""Extra features (ECONAVI, filter alert, ...) built from REGISTER answers."""
import asyncio
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))

from custom_components.panasmart.panasonic_iot_tw_api import (  # noqa: E402
    catalog, features as feat, local, panasonic_iot_tw_api)
from custom_components.panasmart.panasonic_iot_tw_api.core import (  # noqa: E402
    UJ_COMMAND_LIST, core)
from custom_components.panasmart.panasonic_iot_tw_api.PanasonicAppliance import (  # noqa: E402
    PanasonicAppliance)
from test_register import LIVING_DEHUMI, STUDIO_DEHUMI, WORKBENCH, body  # noqa: E402

# LivingRoom AC read-all at 05:32Z Dec 19 (filter alert on).
LIVING_AC_ALL = ('4F00080000000100000200030300180400170500000800010B00000C00000F0000110000'
                 '1200011500001700001A00001B00001E00011F00002100152200482300002400002700'
                 '072857B3290000D6')


def reg(hexstr):
    return local.parse_register(local.parse_reply(body(hexstr)))


def keys(features):
    return [(f.key, f.platform) for f in features]


def test_uj_features_from_register():
    got = keys(feat.available_features(1, reg(WORKBENCH)['services']))
    for item in [('sleep', 'switch'), ('nanoe', 'switch'), ('econavi', 'switch'),
                 ('boost', 'switch'), ('mildew_proof', 'switch'),
                 ('beeper', 'switch'), ('display', 'select'),
                 ('horizontal_vane', 'select'), ('filter_alert', 'binary_sensor'),
                 ('filter_reset', 'button'), ('on_timer', 'number'),
                 ('off_timer', 'number'), ('power', 'sensor'),
                 ('current', 'sensor'), ('error_code', 'sensor')]:
        assert item in got
    # Not listed by the UJ: no entity.
    assert ('child_lock', 'switch') not in got
    assert ('self_clean', 'switch') not in got
    assert ('indoor_humidity', 'sensor') not in got


def test_dehumidifier_features_from_register():
    studio = keys(feat.available_features(4, reg(STUDIO_DEHUMI)['services']))
    assert ('nanoe', 'switch') in studio and ('beeper', 'switch') in studio
    assert ('off_timer', 'number') in studio and ('error_code', 'sensor') in studio
    assert ('filter_reset', 'button') not in studio


def test_cloud_list_offers_only_writable_listed_features():
    got = keys(feat.available_features(1, None, UJ_COMMAND_LIST))
    assert ('econavi', 'switch') in got and ('nanoe', 'switch') in got
    assert ('beeper', 'switch') in got and ('on_timer', 'number') in got
    assert ('filter_alert', 'binary_sensor') not in got  # read-only: unknown
    assert ('sleep', 'switch') not in got  # not in the cloud list


def test_decode_and_encode():
    by_key = {f.key: f for f in feat.AC_FEATURES if f.platform != 'button'}
    beeper = by_key['beeper']
    assert feat.decode(beeper, 0) is True and feat.decode(beeper, 1) is False
    assert feat.encode(beeper, True) == 0 and feat.encode(beeper, False) == 1
    assert feat.decode(by_key['econavi'], 1) is True
    assert feat.encode(by_key['econavi'], False) == 0
    assert feat.decode(by_key['filter_alert'], 1) is True
    assert feat.decode(by_key['error_code'], 0xFFFF) is None
    assert feat.decode(by_key['power'], 7) == 7
    dehumi = {f.key: f for f in feat.DEHUMIDIFIER_FEATURES}
    assert feat.decode(dehumi['current'], 23) == 2.3
    reset = next(f for f in feat.AC_FEATURES if f.key == 'filter_reset')
    assert feat.encode(reset, None) == 0


def test_select_options_and_ranges():
    services = reg(WORKBENCH)['services']
    display = next(f for f in feat.AC_FEATURES if f.key == 'display')
    assert feat.select_options(display, services[0x1F]) == [
        (0, '亮'), (1, '暗'), (2, '關'), (3, '自動')]
    vane = next(f for f in feat.AC_FEATURES if f.key == 'horizontal_vane')
    assert feat.select_options(vane, services[0x11])[0] == (0, '自動')
    timer = next(f for f in feat.AC_FEATURES if f.key == 'on_timer')
    assert feat.number_range(timer, services[0x0B]) == (0, 1440)
    dehumi_timer = feat.DEHUMIDIFIER_FEATURES[0]
    assert feat.number_range(dehumi_timer, reg(STUDIO_DEHUMI)['services'][0x02]) == (0, 12)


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


def living_ac(monkeypatch=None):
    register = reg(WORKBENCH)
    dev = catalog.device_from_scan({'host': '192.168.21.193', 'mac': '02a0b0000004',
                                    'register': register}, 'LivingRoom')
    c = core()
    module = FakeModule(local.parse_all_states(local.parse_reply(body(LIVING_AC_ALL))),
                        register)
    c.local_modules[dev['GWID']] = module
    appliance = PanasonicAppliance(dev, c)
    return appliance, module


def test_appliance_reads_filter_alert_and_resets_it():
    appliance, module = living_ac()
    assert appliance.async_load_register is not None
    asyncio.run(appliance.async_load_register())
    assert asyncio.run(appliance.async_update_features()) is True
    alert = appliance.get_feature('filter_alert')
    assert alert.platform == 'binary_sensor'
    assert appliance.get_feature_value(alert) is True
    assert appliance.get_feature_value(appliance.get_feature('beeper')) is False
    assert appliance.get_feature_value(appliance.get_feature('nanoe')) is True
    assert appliance.get_feature_value(appliance.get_feature('power')) == 7
    reset = next(f for f in appliance.get_features() if f.key == 'filter_reset')
    assert asyncio.run(appliance.async_set_feature(reset)) is True
    assert module.writes == [(1, 0x12, 0)]
    assert appliance.get_feature_value(alert) is False


def test_appliance_switch_by_key():
    appliance, module = living_ac()
    asyncio.run(appliance.async_load_register())
    asyncio.run(appliance.async_update_features())
    assert asyncio.run(appliance.async_set_feature('econavi', True)) is True
    assert module.writes[-1] == (1, 0x1B, 1)
    assert appliance.get_feature_value(appliance.get_feature('econavi')) is True
    assert asyncio.run(appliance.async_set_feature('beeper', False)) is True
    assert module.writes[-1] == (1, 0x1E, 1)


def test_read_only_feature_cannot_be_written():
    appliance, _ = living_ac()
    asyncio.run(appliance.async_load_register())
    try:
        asyncio.run(appliance.async_set_feature(appliance.get_feature('power'), 1))
    except ValueError:
        pass
    else:
        raise AssertionError('wrote a read-only feature')


def test_unlisted_cloud_device_gets_list_from_register(monkeypatch):
    """A cloud device with no command list (new model) is added once its
    module answers REGISTER."""
    api = panasonic_iot_tw_api()
    api.appliances = api.core.appliances
    register = reg(LIVING_DEHUMI)
    dev = {'DeviceID': 1, 'DeviceType': 4, 'NickName': 'NewDehumi', 'AreaID': 7,
           'ModelType': 'XYZ', 'Model': 'F-YNEW', 'GWID': '02A0B0000003',
           'auth': 'a', 'CommandList': None}
    api.core.unlisted_devices.append(dev)

    async def check(ip, mac):
        return ip == '192.168.21.194'
    monkeypatch.setattr(api, 'async_check_module', check)

    async def fake_register(self):
        return register
    monkeypatch.setattr(local.LocalModule, 'register', fake_register)
    added = asyncio.run(api.async_add_unlisted({'02:a0:b0:00:00:03': '192.168.21.194',
                                                 '02a0b0000003': '192.168.21.194'}))
    assert [a.get_name() for a in added] == ['NewDehumi']
    assert api.core.unlisted_devices == []
    assert api.get_all_appliances()[0].get_local_host() == '192.168.21.194'
    assert dev['CommandList']['Source'] == 'register'
    assert '智慧節能' in added[0].get_preset_mode_list()
    assert ('nanoe', 'switch') in keys(added[0].get_features())
    assert 7 in api.core.area_list


def test_unlisted_device_skipped_without_module():
    api = panasonic_iot_tw_api()
    dev = {'DeviceID': 1, 'DeviceType': 4, 'NickName': 'Far', 'GWID': 'AABBCCDDEEFF',
           'CommandList': None}
    api.core.unlisted_devices.append(dev)
    assert asyncio.run(api.async_add_unlisted({})) == []
    assert api.core.unlisted_devices == [dev]


def test_pm25_only_when_listed():
    services = dict(reg(WORKBENCH)['services'])
    assert ('pm25', 'sensor') not in keys(feat.available_features(1, services))
    services[0x37] = {'writable': False, 'hi': 0, 'lo': 255, 'value': 255}
    services[0x38] = {'writable': True, 'hi': 0, 'lo': 3, 'value': 3}
    got = keys(feat.available_features(1, services))
    assert ('pm25', 'sensor') in got and ('pm25_when_off', 'switch') in got
    pm = next(f for f in feat.AC_FEATURES if f.key == 'pm25')
    assert feat.decode(pm, 12) == 12 and feat.decode(pm, 0xFFFF) is None
