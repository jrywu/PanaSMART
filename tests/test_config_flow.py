"""Config flow tests in HA's test harness.

Need pytest-homeassistant-custom-component; run with:
  python -m pytest -p pytest_homeassistant_custom_component -o asyncio_mode=auto tests/test_config_flow.py
"""
import pytest

pytest.importorskip("pytest_homeassistant_custom_component")
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.panasonic_smart_app.const import DOMAIN
from custom_components.panasonic_smart_app.panasonic_iot_tw_api import AuthError, CannotConnect

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

FLOW = "custom_components.panasonic_smart_app.config_flow"


class App:
    def __init__(self, gwid, name, host=None):
        self._g, self._n, self._h = gwid, name, host

    def get_gwid(self): return self._g
    def get_name(self): return self._n
    def get_model(self): return "CS-UJ22BA2"
    def get_local_host(self): return self._h


class Api:
    def __init__(self, apps): self.apps = apps
    def get_all_appliances(self): return self.apps
    async def async_setup_local(self, *a, **k): return {}
    async def async_init_local_only(self, *a, **k): return self.apps


async def test_cloud_flow(hass):
    api = Api([App("02A0B0000002", "Workbench", "192.168.21.190"), App("02A0B0000003", "DehumiLiving")])
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "user"
    with patch(f"{FLOW}.async_sign_in", return_value=api):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": "Me@x", "password": "pw"})
    assert r["step_id"] == "local" and "192.168.21.190" in r["description_placeholders"]["found"]
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"local_control": True, "control": "lan", "local_hosts": "", "cloud_only": []})
    assert r["step_id"] == "devices"
    with patch("custom_components.panasonic_smart_app.async_setup_entry", return_value=True):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"devices": ["02A0B0000002"]})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"]["mode"] == "cloud" and r["data"]["username"] == "Me@x"
    assert r["options"]["control"] == "lan" and r["options"]["devices"] == ["02A0B0000002"]
    assert r["result"].unique_id == "me@x"


@pytest.mark.parametrize("exc,err", [(AuthError, "invalid_auth"), (CannotConnect, "cannot_connect")])
async def test_sign_in_errors(hass, exc, err):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(f"{FLOW}.async_sign_in", side_effect=exc):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": "a", "password": "b"})
    assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": err}


async def test_incomplete_credentials(hass):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": "a"})
    assert r["errors"] == {"base": "cloud_credentials_incomplete"}


async def test_lan_only_flow(hass):
    api = Api([App("02A0B0000003", "FYTW 21B4", "192.168.21.194")])
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(f"{FLOW}.panasonic_iot_tw_api", return_value=api):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"manual": True})
        assert r["step_id"] == "lan"
        with patch("custom_components.panasonic_smart_app.async_setup_entry", return_value=True):
            r = await hass.config_entries.flow.async_configure(r["flow_id"], {"devices": ["02A0B0000003"], "local_hosts": ""})
    assert r["type"] is FlowResultType.CREATE_ENTRY and r["data"] == {"mode": "local"}
    assert r["options"]["control"] == "lan"


async def test_lan_only_nothing_found(hass):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(f"{FLOW}.panasonic_iot_tw_api", return_value=Api([])):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"manual": True})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "no_devices_found"


async def test_reauth(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    entry = MockConfigEntry(domain=DOMAIN, unique_id="me", data={"mode": "cloud", "username": "me", "password": "old", "host": "h"})
    entry.add_to_hass(hass)
    r = await entry.start_reauth_flow(hass)
    assert r["step_id"] == "reauth_confirm"
    with patch(f"{FLOW}.async_sign_in", return_value=Api([])), \
         patch("custom_components.panasonic_smart_app.async_setup_entry", return_value=True):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"password": "new"})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reauth_successful"
    assert entry.data["password"] == "new"
