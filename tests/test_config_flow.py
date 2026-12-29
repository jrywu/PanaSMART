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
from homeassistant.helpers.selector import TextSelector, TextSelectorType

from custom_components.panasmart.const import DOMAIN
from pypanasmart import AuthError, CannotConnect, PanaSmart
from pypanasmart.core import DISCOVER_ENDPOINT, LOGIN_ENDPOINT, core

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

FLOW = "custom_components.panasmart.config_flow"


def assert_password_selector(result):
    selector = result["data_schema"].schema["password"]
    assert isinstance(selector, TextSelector)
    assert selector.config["type"] == TextSelectorType.PASSWORD


@pytest.fixture
def shared_token(tmp_path, monkeypatch):
    cache = tmp_path / "cptoken.json"
    cache.write_text('{"CPToken":"other","ExpireTime":"20991231235959"}')
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))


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
    api = Api([App("02A0B0000002", "AC1", "192.0.2.12"), App("02A0B0000003", "DryerB")])
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "user"
    assert_password_selector(r)
    with patch(f"{FLOW}.async_sign_in", return_value=api):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": "Me@x", "password": "pw"})
    assert r["step_id"] == "local" and "192.0.2.12" in r["description_placeholders"]["found"]
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"local_control": True, "control": "lan", "local_hosts": "", "cloud_only": []})
    assert r["step_id"] == "devices"
    with patch("custom_components.panasmart.async_setup_entry", return_value=True):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"devices": ["02A0B0000002"]})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"]["mode"] == "cloud" and r["data"]["username"] == "Me@x"
    assert r["options"]["control"] == "lan" and r["options"]["devices"] == ["02A0B0000002"]
    assert r["result"].unique_id == "me@x"


async def test_second_account(hass, shared_token):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    token = {"CPToken": "second", "ExpireTime": "20991231235959"}
    devices = {"State": "success", "GwList": [{
        "GWID": "02A0B0000002", "Auth": "a", "AreaID": 1, "NickName": "Office",
        "Model": "CS-UJ22BA2", "DeviceType": 1, "ModelType": "UJ", "Devices": [{"DeviceID": 1}],
    }]}
    with patch.object(core, "fetch", side_effect=[token, devices]) as fetch, \
         patch.object(PanaSmart, "async_setup_local"):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"username": "second", "password": "pw"})
    login, discover = fetch.await_args_list
    assert login.kwargs["endpoint"] == LOGIN_ENDPOINT
    assert login.kwargs["data"]["MemId"] == "second" and login.kwargs["data"]["PW"] == "pw"
    assert discover.kwargs["endpoint"] == DISCOVER_ENDPOINT
    assert discover.kwargs["headers"]["CPToken"] == "second"
    assert r["step_id"] == "local" and "Office" in r["description_placeholders"]["found"]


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
    api = Api([App("02A0B0000003", "TestUnit", "192.0.2.14")])
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(f"{FLOW}.PanaSmart", return_value=api):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"manual": True})
        assert r["step_id"] == "lan"
        with patch("custom_components.panasmart.async_setup_entry", return_value=True):
            r = await hass.config_entries.flow.async_configure(r["flow_id"], {"devices": ["02A0B0000003"], "local_hosts": ""})
    assert r["type"] is FlowResultType.CREATE_ENTRY and r["data"] == {"mode": "local"}
    assert r["options"]["control"] == "lan"


async def test_lan_only_nothing_found(hass):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(f"{FLOW}.PanaSmart", return_value=Api([])):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"manual": True})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "no_devices_found"


async def test_reauth(hass, shared_token):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    entry = MockConfigEntry(domain=DOMAIN, unique_id="me", data={"mode": "cloud", "username": "me", "password": "old", "host": "h"})
    entry.add_to_hass(hass)
    r = await entry.start_reauth_flow(hass)
    assert r["step_id"] == "reauth_confirm"
    assert_password_selector(r)
    with patch.object(core, "fetch", return_value={"State": "fail", "StateMsg": "密碼錯誤"}) as fetch:
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"password": "wrong"})
    assert r["errors"] == {"base": "invalid_auth"}
    assert entry.data["password"] == "old"
    fetch.assert_awaited_once()
    request = fetch.await_args.kwargs
    assert request["endpoint"] == LOGIN_ENDPOINT
    assert request["data"]["MemId"] == "me" and request["data"]["PW"] == "wrong"
    with patch(f"{FLOW}.async_sign_in", return_value=Api([])), \
         patch("custom_components.panasmart.async_setup_entry", return_value=True):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"password": "new"})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reauth_successful"
    assert entry.data["password"] == "new"


async def test_two_entries_and_reauth(hass, tmp_path, monkeypatch):
    """Set up two selected lists and reload only the reauthenticated entry."""
    import json
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from pytest_homeassistant_custom_component.common import start_reauth_flow

    ids = {"one": ["02A0B0000001", "02A0B0000002"], "two": ["02A0B0000003"]}
    logins = []
    discovered = []

    async def request(method, url, headers, data, **kwargs):
        assert kwargs["allow_redirects"] is False
        if method == "POST":
            assert url.endswith(LOGIN_ENDPOINT)
            payload = json.loads(data)
            account = payload["MemId"]
            logins.append((account, payload["PW"]))
            body = {"CPToken": account, "ExpireTime": "20991231235959"}
        else:
            assert url.endswith(DISCOVER_ENDPOINT)
            account = headers["CPToken"]
            discovered.append(account)
            body = {"State": "success", "GwList": [
                {"GWID": gid, "Auth": "a", "AreaID": 1, "NickName": "Unit",
                 "Model": "AC", "DeviceType": 1, "ModelType": "UJ", "Devices": [{"DeviceID": 1}]}
                for gid in ids[account]]}
        return SimpleNamespace(status=200, json=AsyncMock(return_value=body))

    def api(entry):
        return hass.data[DOMAIN][entry.entry_id]["api"]

    def cache(entry):
        return tmp_path / f"{DOMAIN}.{entry.entry_id}.token"

    async def add(account):
        flow = hass.config_entries.flow
        r = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await flow.async_configure(r["flow_id"], {"username": account, "password": "old"})
        assert r["step_id"] == "local"
        r = await flow.async_configure(r["flow_id"], {"local_control": False})
        assert list(r["data_schema"].schema["devices"].options) == ids[account]
        selected = ids[account][-1:]
        r = await flow.async_configure(r["flow_id"], {"devices": selected})
        await hass.async_block_till_done()
        entry = r["result"]
        assert [a.get_gwid() for a in api(entry).all_appliances] == ids[account]
        assert [a.get_gwid() for a in api(entry).appliances] == selected
        assert json.loads(cache(entry).read_text())["CPToken"] == account
        return entry

    session = SimpleNamespace(closed=False, request=request)
    original = type(hass.config).path

    def entry_path(config, *parts):
        if parts and str(parts[-1]).endswith(".token"):
            return str(tmp_path / parts[-1])
        return original(config, *parts)

    monkeypatch.setattr(type(hass.config), "path", entry_path)
    with (
        patch("pypanasmart.core.REQUEST_SPACING", 0),
        patch(f"{FLOW}.async_get_clientsession", return_value=session),
        patch("custom_components.panasmart.async_get_clientsession", return_value=session),
        patch.object(PanaSmart, "async_setup_local"),
        patch("custom_components.panasmart.PanasonicDataUpdateCoordinator._async_update_data", return_value={}),
        patch.object(config_entries.ConfigEntries, "async_forward_entry_setups"),
        patch.object(config_entries.ConfigEntries, "async_unload_platforms", return_value=True),
    ):
        one, two = await add("one"), await add("two")
        previous, other = api(one), api(two)
        saved = cache(two).read_bytes(), cache(two).stat().st_mtime_ns
        before = dict(two.data), dict(two.options)
        logins.clear()
        discovered.clear()
        r = await start_reauth_flow(hass, one)
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"password": "new"})
        await hass.async_block_till_done()
        assert r["reason"] == "reauth_successful" and one.data["password"] == "new"
        assert logins == [("one", "new")]
        assert discovered == ["one", "one"]
        assert api(one) is not previous
        assert [a.get_gwid() for a in api(one).appliances] == ids["one"][-1:]
        assert api(two) is other and before == (dict(two.data), dict(two.options))
        assert [a.get_gwid() for a in other.appliances] == ids["two"]
        assert saved == (cache(two).read_bytes(), cache(two).stat().st_mtime_ns)


@pytest.mark.parametrize("reauth", [False, True])
@pytest.mark.parametrize("status,body,error", [
    (417, {"State": "fail", "StateMsg": "密碼錯誤"}, "invalid_auth"),
    (417, ValueError("private-body"), "cannot_connect"),
    (200, ValueError("private-body"), "cannot_connect"),
    (200, {"State": "fail", "StateMsg": "private-unrecognized"}, "cannot_connect"),
    (200, {"CPToken": "private-token", "ExpireTime": "bad"}, "cannot_connect"),
    (200, {"CPToken": "private-token", "ExpireTime": "20991231235959"}, "cannot_connect"),
    (307, None, "cannot_connect"),
])
async def test_failed_form_preserves_state(hass, tmp_path, reauth, status, body, error, caplog):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    flow = hass.config_entries.flow
    payload = {"password": "private-password"}
    if reauth:
        entry = MockConfigEntry(domain=DOMAIN, unique_id="demo", data={"username": "demo", "password": "old"})
        entry.add_to_hass(hass)
        start = await entry.start_reauth_flow(hass)
    else:
        payload["username"] = "demo"
        start = await flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})

    def entries():
        return [(e.entry_id, dict(e.data), dict(e.options)) for e in hass.config_entries.async_entries(DOMAIN)]

    before = entries()
    cache = tmp_path / "cptoken.json"
    cache.write_bytes(b'{"CPToken":"saved","ExpireTime":"20991231235959"}')
    saved = cache.read_bytes()
    decode = AsyncMock(side_effect=body) if isinstance(body, Exception) else AsyncMock(return_value=body)
    replies = [SimpleNamespace(status=status, json=decode),
               SimpleNamespace(status=200, json=AsyncMock(return_value={"State": "success"}))]
    session = SimpleNamespace(closed=False, request=AsyncMock(side_effect=replies))
    with (
        patch("tempfile.tempdir", str(tmp_path)),
        patch("pypanasmart.core.REQUEST_SPACING", 0),
        patch(f"{FLOW}.async_get_clientsession", return_value=session),
        patch.object(config_entries.ConfigEntries, "async_reload") as reload_entry,
    ):
        result = await flow.async_configure(start["flow_id"], payload)
        await hass.async_block_till_done()
        reload_entry.assert_not_awaited()
    assert result["step_id"] == start["step_id"] and result["errors"] == {"base": error}
    assert entries() == before and cache.read_bytes() == saved
    calls = session.request.await_args_list
    expected = ["POST", "GET"] if isinstance(body, dict) and body.get("ExpireTime") == "20991231235959" else ["POST"]
    assert [c.kwargs["method"] for c in calls] == expected
    assert all(c.kwargs["allow_redirects"] is False for c in calls)
    assert "private-" not in caplog.text
