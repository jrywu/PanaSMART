"""Set up the integration in HA's test harness with one LAN-only AC and
check the feature entities (Need pytest-homeassistant-custom-component)."""
import pytest

pytest.importorskip("pytest_homeassistant_custom_component")
from unittest.mock import patch

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.panasmart.const import DOMAIN
from pypanasmart import (
    catalog, local, PanaSmart)
from fixtures import LIVING_AC_ALL, WORKBENCH, FakeModule, body, reg

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


def make_api():
    api = PanaSmart()
    register = reg(WORKBENCH)
    module = FakeModule(local.parse_all_states(local.parse_reply(body(LIVING_AC_ALL))),
                        register)

    async def init_local_only(networks=None, names=None):
        from pypanasmart.PanasonicAppliance import (
            PanasonicAppliance)
        dev = catalog.device_from_scan({'host': '192.168.21.193', 'mac': '02a0b0000004',
                                        'register': register}, 'LivingRoom')
        api.core.local_modules[dev['GWID']] = module
        appliance = PanasonicAppliance(dev, api.core)
        appliance.set_register(register)
        api.appliances = [appliance]
        api.core.cloud_control = False
        return api.appliances

    async def setup_local(*a, **k):
        return {}

    async def maintain(*a, **k):
        return False
    api.async_init_local_only = init_local_only
    api.async_setup_local = setup_local
    api.async_maintain_local = maintain
    return api, module


async def test_feature_entities(hass):
    api, module = make_api()
    entry = MockConfigEntry(domain=DOMAIN, data={"mode": "local"},
                            options={"control": "lan"}, unique_id="local")
    entry.add_to_hass(hass)
    with patch("custom_components.panasmart.PanaSmart",
               return_value=api):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    reg_ = er.async_get(hass)
    ids = {e.unique_id: e.entity_id for e in
           er.async_entries_for_config_entry(reg_, entry.entry_id)}
    gid = api.appliances[0].get_id()
    for key in ('econavi', 'nanoe', 'sleep', 'beeper', 'filter_alert',
                'filter_reset', 'display', 'horizontal_vane', 'on_timer', 'power'):
        assert f"{gid}.{key}" in ids, key

    econavi = ids[f"{gid}.econavi"]
    assert econavi.startswith("switch.livingroom_")
    assert hass.states.get(econavi).state == "off"
    assert hass.states.get(ids[f"{gid}.filter_alert"]).state == "on"
    assert hass.states.get(ids[f"{gid}.beeper"]).state == "off"
    assert hass.states.get(ids[f"{gid}.display"]).state == "bright"
    assert hass.states.get(ids[f"{gid}.display"]).attributes["options"] == [
        "bright", "dim", "off", "auto"]
    energy = ids[f"{gid}.energy_kwh"]
    assert energy == "sensor.livingroom_energy"
    assert hass.states.get(energy).attributes["friendly_name"] == "LivingRoom Energy"
    inside = ids[f"{gid}.attr_inside_temperature"]
    assert hass.states.get(inside).attributes["friendly_name"] == "LivingRoom Inside temperature"

    await hass.services.async_call("switch", "turn_on", {"entity_id": econavi},
                                   blocking=True)
    assert module.writes[-1] == (1, 0x1B, 1)
    assert hass.states.get(econavi).state == "on"

    await hass.services.async_call("button", "press",
                                   {"entity_id": ids[f"{gid}.filter_reset"]},
                                   blocking=True)
    assert (1, 0x12, 0) in module.writes
    await hass.async_block_till_done()
    assert hass.states.get(ids[f"{gid}.filter_alert"]).state == "off"

    await hass.services.async_call("number", "set_value",
                                   {"entity_id": ids[f"{gid}.off_timer"], "value": 90},
                                   blocking=True)
    assert module.writes[-1] == (1, 0x0C, 90)


async def test_traditional_chinese_names(hass):
    """With HA set to Traditional Chinese, entity names and options are translated."""
    hass.config.language = "zh-Hant"
    api, _ = make_api()
    entry = MockConfigEntry(domain=DOMAIN, data={"mode": "local"},
                            options={"control": "lan"}, unique_id="local")
    entry.add_to_hass(hass)
    with patch("custom_components.panasmart.PanaSmart", return_value=api):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    ids = {e.unique_id: e.entity_id for e in
           er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}
    gid = api.appliances[0].get_id()

    def name(key):
        return hass.states.get(ids[f"{gid}.{key}"]).attributes["friendly_name"]
    assert name("energy_kwh") == "LivingRoom 累積用電量"
    assert name("attr_inside_temperature") == "LivingRoom 室內溫度"
    assert name("filter_alert") == "LivingRoom 濾網清洗通知"
    assert name("display") == "LivingRoom 顯示"


async def test_temperature_is_rounded(hass):
    api, _ = make_api()
    entry = MockConfigEntry(domain=DOMAIN, data={"mode": "local"},
                            options={"control": "lan"}, unique_id="local")
    entry.add_to_hass(hass)
    with patch("custom_components.panasmart.PanaSmart", return_value=api):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    ids = {e.unique_id: e.entity_id for e in
           er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}
    gid = api.appliances[0].get_id()
    from custom_components.panasmart.sensor import PanasonicClimateSensor
    ent = next(e for e in hass.data["entity_components"]["sensor"].entities
               if e.entity_id == ids[f"{gid}.attr_inside_temperature"])
    assert isinstance(ent, PanasonicClimateSensor)
    appliance = api.appliances[0]
    appliance.samples['inside_temperature'].extend([20, 21, 21])
    value = ent.get("attr_inside_temperature")
    assert value == round(value, 1)
    assert value == appliance.get_inside_temperature_average()


async def test_new_device_types_from_catalog(hass):
    """A purifier and a washer, known only from the bundled catalog."""
    from pypanasmart.PanasonicAppliance import PanasonicAppliance
    api = PanaSmart()
    units = {
        'LHW': ('Purifier', 'AABBCCDDEE01',
                {0x00: 1, 0x01: 3, 0x07: 1, 0x50: 12, 0x51: 1, 0x52: 2, 0x53: 0}),
        'KBS': ('Washer', 'AABBCCDDEE02',
                {0x50: 2, 0x54: 5, 0x55: 16, 0x13: 42, 0x15: 0, 0x19: 0}),
    }

    async def init_local_only(networks=None, names=None):
        api.appliances = []
        for model_type, (name, gwid, states) in units.items():
            command_list = catalog.bundled_command_list(model_type)
            dev = {'DeviceID': 1, 'DeviceType': command_list['DeviceType'],
                   'NickName': name, 'AreaID': None, 'ModelType': model_type,
                   'Model': model_type, 'GWID': gwid, 'auth': '',
                   'CommandList': command_list}
            api.core.local_modules[gwid] = FakeModule(states)
            api.appliances.append(PanasonicAppliance(dev, api.core))
        api.core.cloud_control = False
        return api.appliances

    async def nothing(*a, **k):
        return {}
    api.async_init_local_only = init_local_only
    api.async_setup_local = nothing
    api.async_maintain_local = nothing

    hass.config.language = "zh-Hant"
    entry = MockConfigEntry(domain=DOMAIN, data={"mode": "local"},
                            options={"control": "lan"}, unique_id="local")
    entry.add_to_hass(hass)
    with patch("custom_components.panasmart.PanaSmart", return_value=api):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    reg_ = er.async_get(hass)
    ids = {e.unique_id: e.entity_id for e in
           er.async_entries_for_config_entry(reg_, entry.entry_id)}
    purifier, washer = (a.get_id() for a in api.appliances)
    fan = hass.states.get(ids[f"{purifier}.fan_speed"])
    assert fan.state == "medium"
    assert fan.attributes["options"] == ["auto", "low", "medium", "high"]
    assert fan.attributes["friendly_name"] == "Purifier 風量"
    assert hass.states.get(ids[f"{purifier}.power"]).state == "on"
    assert hass.states.get(ids[f"{purifier}.pm25"]).state == "12"
    run = hass.states.get(ids[f"{washer}.run_state"])
    assert run.state == "running"
    assert run.attributes["options"] == ["standby", "running", "scheduled", "finished"]
    assert hass.states.get(ids[f"{washer}.course"]).state == "夜靜行程"
    assert hass.states.get(ids[f"{washer}.stage"]).state == "脫水"
    assert hass.states.get(ids[f"{washer}.remaining_time"]).state == "42"
    # No write entities for a washer.
    assert not any(e.startswith(("switch.", "select.", "number.", "button."))
                   for u, e in ids.items() if u.startswith(washer))


async def test_climate_uses_home_assistant_attributes(hass):
    """PanaSMART must not override the climate attribute dicts: HA adds keys
    there that others rely on (Google Assistant reads temperature_unit)."""
    from homeassistant.components.climate import ClimateEntity
    from custom_components.panasmart.climate import PanasonicClimate
    assert PanasonicClimate.capability_attributes is ClimateEntity.capability_attributes
    assert PanasonicClimate.state_attributes is ClimateEntity.state_attributes

    api, module = make_api()
    entry = MockConfigEntry(domain=DOMAIN, data={"mode": "local"},
                            options={"control": "lan"}, unique_id="local")
    entry.add_to_hass(hass)
    with patch("custom_components.panasmart.PanaSmart", return_value=api):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    climate = hass.states.get("climate.livingroom")
    for key in ("hvac_modes", "min_temp", "max_temp", "current_temperature",
                "temperature", "fan_modes", "swing_modes"):
        assert key in climate.attributes, key


async def test_temperature_average_survives_restart(hass):
    """Readings saved before a restart go back into the average."""
    import datetime
    from homeassistant.core import State
    from pytest_homeassistant_custom_component.common import (
        mock_restore_cache_with_extra_data)
    api, _ = make_api()
    entry = MockConfigEntry(domain=DOMAIN, data={"mode": "local"},
                            options={"control": "lan"}, unique_id="local")
    entry.add_to_hass(hass)
    saved = {"samples_state": {"time": datetime.datetime.now().isoformat(),
                               "samples": [30, 30, 30]}}
    mock_restore_cache_with_extra_data(hass, [
        (State("sensor.livingroom_inside_temperature", "30.0"), saved)])
    with patch("custom_components.panasmart.PanaSmart", return_value=api):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    appliance = api.appliances[0]
    recent = list(appliance.samples['inside_temperature'])
    assert recent[:3] == [30, 30, 30]
    assert len(recent) >= 4
