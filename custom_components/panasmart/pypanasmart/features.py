"""Extra appliance features beyond the climate / humidifier controls.

TaiSEIA 101 gives every feature a fixed service number per device type
(sleep, nanoeX, ECONAVI, filter alert, ...). A module's REGISTER answer says
which services the appliance has and whether each can be written; the
cloud's CommandList says the same for the writable ones. This table says
what each service means and how to show it, so any front end (Home
Assistant or another) can build entities from get_features() without
knowing service numbers.

Service meanings follow the TaiSEIA 101 tables as used by tsunglung/taixia
and n71154plus/panasonic_taiseia_local (see NOTICE).
"""
from dataclasses import dataclass, field

from .local import enum_values

SWITCH = 'switch'
SELECT = 'select'
NUMBER = 'number'
SENSOR = 'sensor'
BINARY = 'binary_sensor'
BUTTON = 'button'

CONFIG = 'config'
DIAGNOSTIC = 'diagnostic'


@dataclass(frozen=True)
class Feature:
    """One appliance feature. key is stable and doubles as the HA
    translation key; name is the Smart App's Chinese label."""
    code: int
    key: str
    name: str
    platform: str
    # SWITCH: (off, on) raw values. Panasonic's beeper uses 0 = on.
    on_off: tuple = (0, 1)
    # SELECT: raw value -> label (None: one option per allowed value).
    options: dict = None
    # NUMBER / SENSOR
    unit: str = None
    scale: float = 1
    minimum: int = None
    maximum: int = None
    device_class: str = None
    category: str = None
    # BUTTON: value written when pressed.
    press_value: int = 0
    # Values that mean "no reading".
    invalid: tuple = (0xFFFF, 0xFF)
    # True: only offered when the appliance says the service is writable.
    needs_write: bool = False
    icon: str = None
    extra: dict = field(default_factory=dict)


AC_FEATURES = (
    Feature(0x05, 'sleep', '舒眠', SWITCH, needs_write=True, icon='mdi:sleep'),
    Feature(0x08, 'nanoe', 'nanoeX', SWITCH, needs_write=True, icon='mdi:atom'),
    Feature(0x0B, 'on_timer', '時間到開', NUMBER, unit='min', minimum=0,
            maximum=1440, needs_write=True, category=CONFIG,
            icon='mdi:timer-play-outline'),
    Feature(0x0C, 'off_timer', '時間到關', NUMBER, unit='min', minimum=0,
            maximum=1440, needs_write=True, category=CONFIG,
            icon='mdi:timer-off-outline'),
    Feature(0x11, 'horizontal_vane', '左右風向設定', SELECT, needs_write=True,
            icon='mdi:arrow-left-right'),
    Feature(0x12, 'filter_alert', '濾網清洗通知', BINARY,
            device_class='problem', category=DIAGNOSTIC, icon='mdi:air-filter'),
    Feature(0x12, 'filter_reset', '濾網已清洗', BUTTON, press_value=0,
            needs_write=True, category=CONFIG, icon='mdi:air-filter'),
    Feature(0x14, 'indoor_humidity', '室內濕度', SENSOR, unit='%',
            device_class='humidity'),
    Feature(0x16, 'air_quality_detect', '空氣偵測', SWITCH, needs_write=True,
            icon='mdi:air-filter'),
    Feature(0x17, 'mildew_proof', '乾燥防霉', SWITCH, needs_write=True,
            icon='mdi:water-off'),
    Feature(0x18, 'self_clean', '自體淨', SWITCH, needs_write=True,
            icon='mdi:broom'),
    Feature(0x1A, 'boost', '急速', SWITCH, needs_write=True,
            icon='mdi:clock-fast'),
    Feature(0x1B, 'econavi', 'ECONAVI', SWITCH, needs_write=True,
            icon='mdi:leaf'),
    Feature(0x1D, 'child_lock', '操作鎖定', SWITCH, needs_write=True,
            category=CONFIG, icon='mdi:lock'),
    Feature(0x1E, 'beeper', '操作提示音', SWITCH, on_off=(1, 0),
            needs_write=True, category=CONFIG, icon='mdi:volume-high'),
    Feature(0x1F, 'display', '顯示', SELECT, needs_write=True,
            category=CONFIG, icon='mdi:brightness-6'),
    Feature(0x24, 'current', '室外機電流', SENSOR, unit='A',
            device_class='current', category=DIAGNOSTIC),
    Feature(0x27, 'power', '即時功率', SENSOR, unit='W',
            device_class='power'),
    Feature(0x29, 'error_code', '錯誤碼', SENSOR, category=DIAGNOSTIC,
            invalid=(0xFFFF,), icon='mdi:alert-circle-outline'),
    # Models with a PM2.5 sensor (not the UJ). The module sends a new
    # sample about every 5 minutes; 0x38 keeps it sampling while off.
    Feature(0x37, 'pm25', 'PM2.5', SENSOR, unit='µg/m³', device_class='pm25'),
    Feature(0x38, 'pm25_when_off', 'PM2.5 關機偵測', SWITCH, needs_write=True,
            category=CONFIG, icon='mdi:air-filter'),
)

DEHUMIDIFIER_FEATURES = (
    Feature(0x02, 'off_timer', '時間到關', NUMBER, unit='h', minimum=0,
            maximum=12, needs_write=True, category=CONFIG,
            icon='mdi:timer-off-outline'),
    Feature(0x0B, 'filter_alert', '濾網清洗通知', BINARY,
            device_class='problem', category=DIAGNOSTIC, icon='mdi:air-filter'),
    Feature(0x0C, 'light', '照明', SWITCH, needs_write=True,
            icon='mdi:lightbulb'),
    Feature(0x0D, 'nanoe', 'nanoeX', SWITCH, needs_write=True, icon='mdi:atom'),
    Feature(0x0F, 'side_vent', '側吹', SWITCH, needs_write=True),
    Feature(0x10, 'quiet', '靜音', SWITCH, needs_write=True,
            icon='mdi:volume-off'),
    Feature(0x12, 'error_code', '錯誤碼', SENSOR, category=DIAGNOSTIC,
            invalid=(0xFFFF,), icon='mdi:alert-circle-outline'),
    Feature(0x13, 'mildew_proof', '乾燥防霉', SWITCH, needs_write=True,
            icon='mdi:water-off'),
    Feature(0x16, 'child_lock', '操作鎖定', SWITCH, needs_write=True,
            category=CONFIG, icon='mdi:lock'),
    Feature(0x18, 'beeper', '操作提示音', SWITCH, on_off=(1, 0),
            needs_write=True, category=CONFIG, icon='mdi:volume-high'),
    Feature(0x19, 'current', '電流', SENSOR, unit='A', scale=0.1,
            device_class='current', category=DIAGNOSTIC),
    Feature(0x1A, 'voltage', '電壓', SENSOR, unit='V',
            device_class='voltage', category=DIAGNOSTIC),
    Feature(0x1B, 'power_factor', '功率因數', SENSOR, unit='%',
            device_class='power_factor', category=DIAGNOSTIC),
    Feature(0x1C, 'power', '即時功率', SENSOR, unit='W',
            device_class='power'),
    Feature(0x25, 'pm25', 'PM2.5', SENSOR, unit='µg/m³', device_class='pm25'),
    Feature(0x52, 'filter_reset', '濾網重置', BUTTON, press_value=1,
            needs_write=True, category=CONFIG, icon='mdi:air-filter'),
    Feature(0x55, 'on_timer', '時間到開', NUMBER, unit='h', minimum=0,
            maximum=12, needs_write=True, category=CONFIG,
            icon='mdi:timer-play-outline'),
)

FEATURES = {1: AC_FEATURES, 4: DEHUMIDIFIER_FEATURES}

# Option keys are language-neutral; Home Assistant translates them
# (Panasonic app wording: 亮 / 暗 / 關 / 自動).
DISPLAY_LABELS = {0: 'bright', 1: 'dim', 2: 'off', 3: 'auto'}
VANE_LABELS = {0: 'auto'}


def _cloud_codes(command_list):
    """Writable service codes in a cloud-shaped CommandList."""
    codes = set()
    for command in (command_list or {}).get('list', []):
        try:
            codes.add(int(str(command['CommandType']), 16))
        except (KeyError, ValueError):
            continue
    return codes


def available_features(device_type, services=None, command_list=None):
    """The features this appliance has.

    services: REGISTER services {code: {'writable', 'hi', 'lo', 'value'}}
    (None when the module was never asked). command_list: the cloud's
    CommandList. With REGISTER, a feature needs its service listed (and
    writable when it needs writing). Without it, only writable features the
    CommandList names are offered, since the cloud says nothing about
    read-only services."""
    table = FEATURES.get(int(device_type or 0), ())
    cloud = _cloud_codes(command_list)
    result = []
    for feature in table:
        if services is not None:
            service = services.get(feature.code)
            if service is None:
                continue
            if feature.needs_write and not service.get('writable'):
                continue
        elif feature.code not in cloud or not feature.needs_write:
            continue
        result.append(feature)
    return result


def select_options(feature, service=None, command_list=None):
    """[(raw, label)] for a SELECT feature."""
    labels = feature.options or (
        DISPLAY_LABELS if feature.key == 'display' else
        VANE_LABELS if feature.key == 'horizontal_vane' else {})
    values = None
    if service is not None:
        values = enum_values(service)
    else:
        for command in (command_list or {}).get('list', []):
            try:
                code = int(str(command['CommandType']), 16)
            except (KeyError, ValueError):
                continue
            if code == feature.code and command.get('ParameterType') == 'enum':
                values = [int(p[1]) for p in command.get('Parameters', [])]
    if not values:
        values = sorted(labels) or [0, 1]
    default = 'position_{}' if feature.key == 'horizontal_vane' else '{}'
    return [(v, labels.get(v, default.format(v))) for v in values]


def number_range(feature, service=None):
    """(min, max) for a NUMBER feature, narrowed by REGISTER when known.
    Timers report their maximum as one 16-bit value."""
    low = feature.minimum if feature.minimum is not None else 0
    high = feature.maximum if feature.maximum is not None else 0xFFFF
    if service is not None and service.get('value'):
        high = min(high, service['value']) if high else service['value']
    return low, high


def decode(feature, raw):
    """Raw service value -> value to show (None for no reading)."""
    if raw is None:
        return None
    try:
        raw = int(raw)
    except (TypeError, ValueError):
        return None
    if raw in feature.invalid and feature.platform in (SENSOR, NUMBER):
        return None
    if feature.platform == SWITCH:
        return raw == feature.on_off[1]
    if feature.platform == BINARY:
        return raw != 0
    if feature.platform in (SENSOR, NUMBER):
        value = raw * feature.scale
        return int(value) if feature.scale == 1 else round(value, 3)
    return raw


def encode(feature, value):
    """Value from a front end -> raw service value to write."""
    if feature.platform == SWITCH:
        return feature.on_off[1] if value else feature.on_off[0]
    if feature.platform == BUTTON:
        return feature.press_value
    if feature.platform == NUMBER:
        return int(round(float(value) / feature.scale))
    return int(value)
