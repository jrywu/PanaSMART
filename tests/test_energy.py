"""Tests for the energy meter and hourly power log (no Home Assistant needed)."""
import asyncio
import datetime as dt
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))

from custom_components.panasonic_smart_app.panasonic_iot_tw_api import energy  # noqa: E402
from custom_components.panasonic_smart_app.panasonic_iot_tw_api.energy import (  # noqa: E402
    EnergyMeter, SOURCE_CLOUD, SOURCE_LOCAL)
from custom_components.panasonic_smart_app.panasonic_iot_tw_api.local import LocalError  # noqa: E402
from custom_components.panasonic_smart_app.panasonic_iot_tw_api.core import (  # noqa: E402
    core, DEHUMIDIFIER_COMMAND_LIST)
from custom_components.panasonic_smart_app.panasonic_iot_tw_api.PanasonicAppliance import (  # noqa: E402
    PanasonicAppliance)

T = dt.datetime(2026, 12, 19, 10, 20)


def at(hours=0, minutes=0):
    return T + dt.timedelta(hours=hours, minutes=minutes)


def day_buckets(values, day=None):
    """24 buckets with values for the first hours."""
    out = [0.0] * 24
    for hour, value in values.items():
        out[hour] = value
    return {(day or T.date()): out}


# -- local counter ---------------------------------------------------------

def test_counter_service_by_type():
    assert energy.counter_service(1) == 0x28
    assert energy.counter_service(4) == 0x1D
    assert energy.counter_service(2) is None


def test_first_counter_is_a_baseline_then_deltas_count():
    m = EnergyMeter()
    assert m.update_counter(7469, at())
    assert m.energy_kwh == 0 and m.source == SOURCE_LOCAL
    m.update_counter(7471, at(minutes=5))
    m.update_counter(7471, at(minutes=6))
    m.update_counter(7472, at(hours=1))
    assert m.energy_kwh == 0.3
    assert m.hour_kwh(at(hours=1), back=1) == 0.2
    assert m.hour_kwh(at(hours=1)) == 0.1


def test_invalid_counter_is_ignored():
    m = EnergyMeter()
    assert not m.update_counter(19999, at())
    assert not m.update_counter(None, at())
    assert not m.update_counter(-1, at())
    assert m.source is None and m.energy_kwh is None


def test_counter_going_down_or_jumping_restarts_baseline():
    m = EnergyMeter()
    m.update_counter(100, at())
    m.update_counter(90, at(minutes=1))
    assert m.energy_kwh == 0 and m.counter == 90
    m.update_counter(90 + energy.COUNTER_MAX_STEP + 1, at(minutes=2))
    assert m.energy_kwh == 0
    m.update_counter(m.counter + 5, at(minutes=3))
    assert m.energy_kwh == 0.5


def test_restored_counter_covers_downtime():
    old = EnergyMeter()
    old.update_counter(22449, at())
    old.update_counter(22459, at(minutes=10))
    stored = json.loads(json.dumps(old.export_state()))
    new = EnergyMeter()
    assert new.restore(old.energy_kwh, stored)
    # HA was down for 3 hours and the AC used 2.5 kWh meanwhile.
    new.update_counter(22484, at(hours=3))
    assert new.energy_kwh == 3.5
    assert new.hour_kwh(at(hours=3)) == 2.5
    assert new.hour_kwh(at(), back=0) == 1.0


def test_meter_value_from_old_sensor_continues():
    m = EnergyMeter()
    m.restore(993.6)
    m.update_counter(22449, at())
    m.update_counter(22452, at(minutes=1))
    assert m.energy_kwh == 993.9


def test_restore_never_moves_meter_down():
    m = EnergyMeter()
    m.restore(10)
    assert not m.restore(5)
    assert m.energy_kwh == 10
    assert not m.restore('junk')


# -- cloud log ---------------------------------------------------------------

def test_cloud_first_fetch_is_baseline_then_hour_deltas():
    m = EnergyMeter()
    assert m.update_cloud(day_buckets({9: 0.5, 10: 0.2}), at())
    assert m.energy_kwh == 0 and m.source == SOURCE_CLOUD
    m.update_cloud(day_buckets({9: 0.5, 10: 0.3}), at(minutes=5))
    assert m.energy_kwh == 0.1


def test_cloud_late_bucket_is_picked_up_next_hour():
    m = EnergyMeter()
    m.update_cloud(day_buckets({10: 0.2}), at())
    m.update_cloud(day_buckets({10: 0.3}), at(minutes=30))
    # At 11:05 the cloud has settled hour 10 at 0.6 and hour 11 shows 0.1.
    m.update_cloud(day_buckets({10: 0.6, 11: 0.1}), at(hours=1, minutes=-15))
    assert m.energy_kwh == 0.5
    assert m.hour_kwh(at(hours=1), back=1) == 0.4
    assert m.hour_kwh(at(hours=1)) == 0.1


def test_cloud_ignores_future_and_shrinking_buckets():
    m = EnergyMeter()
    m.update_cloud(day_buckets({10: 0.2, 15: 9.0}), at())
    m.update_cloud(day_buckets({10: 0.1}), at(minutes=5))
    assert m.energy_kwh == 0


def test_cloud_midnight_needs_yesterday():
    m = EnergyMeter()
    night = dt.datetime(2026, 12, 20, 0, 6)
    assert m.cloud_days_needed(night) == [dt.date(2026, 12, 19), dt.date(2026, 12, 20)]
    assert m.cloud_days_needed(at()) == [T.date()]
    m.update_cloud(day_buckets({23: 0.2}), dt.datetime(2026, 12, 19, 23, 40))
    m.update_cloud({dt.date(2026, 12, 19): day_buckets({23: 0.5})[T.date()],
                    dt.date(2026, 12, 20): [0.1] + [0.0] * 23}, night)
    assert m.energy_kwh == 0.4


def test_cloud_restart_fetches_missed_days_and_counts_them():
    old = EnergyMeter()
    old.update_cloud(day_buckets({10: 0.2}), at())
    stored = json.loads(json.dumps(old.export_state()))
    new = EnergyMeter()
    new.restore(None, stored)
    later = at(hours=20)  # next day 06:20
    assert new.cloud_days_needed(later) == [T.date(), later.date()]
    new.update_cloud({T.date(): day_buckets({10: 0.5, 20: 1.0})[T.date()],
                      later.date(): [0.0] * 6 + [0.2] + [0.0] * 17}, later)
    assert new.energy_kwh == 1.5


def test_switching_source_does_not_double_count():
    m = EnergyMeter()
    m.update_cloud(day_buckets({10: 0.2}), at())
    m.update_cloud(day_buckets({10: 0.4}), at(minutes=5))
    m.update_counter(500, at(minutes=10))
    m.update_counter(501, at(minutes=11))
    assert m.energy_kwh == 0.3
    m.update_cloud(day_buckets({10: 0.9}), at(minutes=15))
    assert m.energy_kwh == 0.3  # new cloud baseline


def test_log_is_48_hours_oldest_first():
    m = EnergyMeter()
    m.update_counter(1, at(hours=-60))
    m.update_counter(3, at(hours=-59))
    m.update_counter(4, at())
    log = m.log(at())
    assert len(log) == 48 and log[-1] == ('2026-12-19T10', 0.1)
    assert all(kwh == 0 for _, kwh in log[:-1])
    assert m.today_kwh(at()) == 0.1


# -- appliance ---------------------------------------------------------------

class Module:
    def __init__(self, states=None, fail=False):
        self.states = states or {}
        self.fail = fail
        self.failures = 0

    async def read_all(self, max_age=2.0):
        if self.fail:
            raise LocalError('down')
        return self.states


def appliance(device_type=4):
    c = core()
    dev = {'DeviceID': 1, 'DeviceType': device_type, 'NickName': 'X', 'AreaID': 7,
           'ModelType': 'NNW-L', 'Model': 'F-YV34NNK', 'GWID': '02a0b0000003',
           'auth': 'x', 'CommandList': DEHUMIDIFIER_COMMAND_LIST}
    a = PanasonicAppliance(dev, c)
    calls = []

    async def power_log(appl, unit='hour', from_date=None, max_num=24, retries=3):
        calls.append(from_date)
        kwh = [0.0] * 24
        kwh[10] = 0.2 + 0.1 * len(calls)
        return {'state': 'success', 'Areas': [{'area_id': 7, 'kwh': kwh}]}
    c.get_power_log = power_log
    return a, c, calls


def test_appliance_uses_module_counter():
    a, c, calls = appliance()
    c.local_modules['02a0b0000003'] = Module({0x1D: 7469})
    assert asyncio.run(a.async_update_energy(at()))
    c.local_modules['02a0b0000003'].states = {0x1D: 7472}
    asyncio.run(a.async_update_energy(at(minutes=1)))
    assert a.get_energy_kwh() == 0.3 and a.get_energy_source() == 'local'
    assert calls == []


def test_appliance_stuck_counter_uses_cloud_every_five_minutes():
    a, c, calls = appliance()
    c.local_modules['02a0b0000003'] = Module({0x1D: 19999})
    asyncio.run(a.async_update_energy(at()))
    asyncio.run(a.async_update_energy(at(minutes=1)))
    asyncio.run(a.async_update_energy(at(minutes=6)))
    assert len(calls) == 2
    assert a.get_energy_source() == 'cloud'
    assert round(a.get_energy_kwh(), 3) == 0.1


def test_appliance_module_outage_waits_for_counter():
    a, c, calls = appliance()
    a.type = 1  # AC counter code; command list does not matter here
    c.local_modules['02a0b0000003'] = Module({0x28: 602})
    asyncio.run(a.async_update_energy(at()))
    c.local_modules['02a0b0000003'].fail = True
    assert asyncio.run(a.async_update_energy(at(minutes=1)))
    assert calls == []
    c.local_modules['02a0b0000003'] = Module({0x28: 610})
    asyncio.run(a.async_update_energy(at(minutes=30)))
    assert a.get_energy_kwh() == 0.8


def test_appliance_without_module_uses_cloud():
    a, c, calls = appliance()
    assert asyncio.run(a.async_update_energy(at()))
    assert calls == [T.date()] and a.get_energy_source() == 'cloud'


def test_counter_above_19999_and_rollover():
    m = EnergyMeter()
    m.update_counter(19998, at())
    assert not m.update_counter(19999, at(minutes=1))
    m.update_counter(20001, at(minutes=2))
    assert m.energy_kwh == 0.3
    m.update_counter(65534, at(minutes=3))   # jump > max step: re-baseline
    m.update_counter(2, at(minutes=4))       # 65534 -> 65535 -> 0 -> 1 -> 2
    assert m.energy_kwh == 0.7
    assert not m.update_counter(0xFFFF, at(minutes=5))
    assert not m.update_counter(True, at(minutes=5))
