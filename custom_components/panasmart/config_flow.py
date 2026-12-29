"""Config flow for PanaSMART: sign in, local control, devices; reauth; options."""
import logging

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector, SelectSelectorConfig, TextSelector, TextSelectorConfig,
    TextSelectorType)

from .const import (
    CONF_CONTROL, CONF_MANUAL, CONF_MODE, CONTROL_HYBRID, CONTROL_LAN,
    MODE_CLOUD, MODE_LOCAL,
    CONF_CLOUD_ONLY, CONF_DEVICES, CONF_LOCAL_CONTROL, CONF_LOCAL_HOSTS,
    CONF_LOCAL_INTERVAL, DEFAULT_HOST, DEFAULT_LOCAL_INTERVAL, DOMAIN)
from pypanasmart import (
    AuthError, CannotConnect, PanaSmart)

_LOGGER = logging.getLogger(__name__)

INTERVAL = vol.All(vol.Coerce(int), vol.Range(min=10, max=300))
PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def async_sign_in(hass, username, password, host=DEFAULT_HOST):
    """Sign in and return the API with its appliances. Raises AuthError or
    CannotConnect."""
    # Always check the credentials from the form.
    api = PanaSmart(token_path=None)
    await api.async_login(username, password,
                          async_get_clientsession(hass), host)
    return api


def appliance_choices(api):
    """{GWID: 'Name (model)'} for a multi-select."""
    return {
        str(a.get_gwid()): f"{a.get_name()} ({a.get_model()})"
        for a in api.get_all_appliances() or []
    }


def local_summary(api):
    """One line per appliance: where it was found, or that it uses the cloud."""
    lines = []
    for a in api.get_all_appliances() or []:
        host = a.get_local_host()
        where = f"LAN {host}" if host else "cloud (no module found)"
        lines.append(f"- {a.get_name()}: {where}")
    return "\n".join(lines) or "-"


class PanaSMARTConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Sign in, then local control, then devices."""

    VERSION = 1

    def __init__(self):
        self._data = {}
        self._options = {}
        self._api = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return PanaSMARTOptionsFlow()

    async def async_step_user(self, user_input=None):
        """Panasonic account (optional), like Xiaomi Miio: the account is
        used to list devices and their names; tick "manual" to set up on
        the LAN only, without an account."""
        errors = {}
        if user_input is not None:
            username = (user_input.get(CONF_USERNAME) or '').strip()
            password = user_input.get(CONF_PASSWORD) or ''
            if user_input.get(CONF_MANUAL):
                return await self.async_step_lan()
            if not username or not password:
                errors['base'] = 'cloud_credentials_incomplete'
            else:
                await self.async_set_unique_id(username.lower())
                self._abort_if_unique_id_configured()
                try:
                    self._api = await async_sign_in(self.hass, username, password)
                except AuthError:
                    errors['base'] = 'invalid_auth'
                except CannotConnect:
                    errors['base'] = 'cannot_connect'
                except Exception:  # noqa: BLE001
                    _LOGGER.error('Unexpected error signing in')
                    errors['base'] = 'cannot_connect'
                else:
                    self._data = {CONF_MODE: MODE_CLOUD, CONF_USERNAME: username,
                                  CONF_PASSWORD: password, CONF_HOST: DEFAULT_HOST}
                    return await self.async_step_local()
        return self.async_show_form(
            step_id='user',
            data_schema=vol.Schema({
                vol.Optional(CONF_USERNAME): str,
                vol.Optional(CONF_PASSWORD): PASSWORD,
                vol.Optional(CONF_MANUAL, default=False): bool,
            }),
            errors=errors,
        )

    async def async_step_lan(self, user_input=None):
        """No account: scan the LAN and add the modules that answer."""
        if self._api is None:
            await self.async_set_unique_id(MODE_LOCAL)
            self._abort_if_unique_id_configured()
            self._api = PanaSmart()
            try:
                await self._api.async_init_local_only()
            except Exception:  # noqa: BLE001
                _LOGGER.error('LAN scan failed')
        choices = appliance_choices(self._api)
        if not choices:
            return self.async_abort(reason='no_devices_found')
        if user_input is None:
            return self.async_show_form(
                step_id='lan',
                data_schema=vol.Schema({
                    vol.Optional(CONF_DEVICES, default=list(choices)):
                        cv.multi_select(choices),
                    vol.Optional(CONF_LOCAL_HOSTS, default=''): str,
                }),
                description_placeholders={'found': local_summary(self._api)},
            )
        return self.async_create_entry(
            title='PanaSMART (LAN)',
            data={CONF_MODE: MODE_LOCAL},
            options={CONF_DEVICES: list(user_input.get(CONF_DEVICES, [])),
                     CONF_LOCAL_HOSTS: user_input.get(CONF_LOCAL_HOSTS, ''),
                     CONF_LOCAL_CONTROL: True,
                     CONF_CONTROL: CONTROL_LAN,
                     CONF_LOCAL_INTERVAL: DEFAULT_LOCAL_INTERVAL})

    async def async_step_local(self, user_input=None):
        """Scan the LAN and show where each unit was found."""
        if user_input is None:
            try:
                await self._api.async_setup_local(scan=True)
            except Exception:  # noqa: BLE001
                _LOGGER.error('LAN scan failed')
            return self.async_show_form(
                step_id='local',
                data_schema=vol.Schema({
                    vol.Optional(CONF_LOCAL_CONTROL, default=True): bool,
                    vol.Optional(CONF_CONTROL, default=CONTROL_HYBRID):
                        SelectSelector(SelectSelectorConfig(options=[CONTROL_HYBRID, CONTROL_LAN], translation_key=CONF_CONTROL)),
                    vol.Optional(CONF_LOCAL_HOSTS, default=''): str,
                    vol.Optional(CONF_CLOUD_ONLY, default=[]):
                        cv.multi_select(appliance_choices(self._api)),
                }),
                description_placeholders={'found': local_summary(self._api)},
            )
        self._options.update({
            CONF_LOCAL_CONTROL: user_input.get(CONF_LOCAL_CONTROL, True),
            CONF_CONTROL: user_input.get(CONF_CONTROL, CONTROL_HYBRID),
            CONF_LOCAL_HOSTS: user_input.get(CONF_LOCAL_HOSTS, ''),
            CONF_CLOUD_ONLY: list(user_input.get(CONF_CLOUD_ONLY, [])),
            CONF_LOCAL_INTERVAL: DEFAULT_LOCAL_INTERVAL,
        })
        return await self.async_step_devices()

    async def async_step_devices(self, user_input=None):
        choices = appliance_choices(self._api)
        if user_input is None:
            return self.async_show_form(
                step_id='devices',
                data_schema=vol.Schema({
                    vol.Optional(CONF_DEVICES, default=list(choices)):
                        cv.multi_select(choices),
                }),
            )
        self._options[CONF_DEVICES] = list(user_input.get(CONF_DEVICES, []))
        return self.async_create_entry(
            title=f"PanaSMART ({self._data[CONF_USERNAME]})",
            data=self._data, options=self._options)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        errors = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            try:
                await async_sign_in(
                    self.hass, entry.data[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                    entry.data.get(CONF_HOST, DEFAULT_HOST))
            except AuthError:
                errors['base'] = 'invalid_auth'
            except CannotConnect:
                errors['base'] = 'cannot_connect'
            except Exception:  # noqa: BLE001
                _LOGGER.error('Unexpected error signing in')
                errors['base'] = 'cannot_connect'
            else:
                updates = {CONF_PASSWORD: user_input[CONF_PASSWORD]}
                if entry.update_listeners and entry.data.get(CONF_PASSWORD) != user_input[CONF_PASSWORD]:
                    # The loaded entry already schedules a reload when its data changes.
                    return self.async_update_and_abort(entry, data_updates=updates)
                return self.async_update_reload_and_abort(entry, data_updates=updates)
        return self.async_show_form(
            step_id='reauth_confirm',
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD}),
            description_placeholders={'username': entry.data[CONF_USERNAME]},
            errors=errors,
        )


class PanaSMARTOptionsFlow(config_entries.OptionsFlow):
    """Local control, devices and poll interval."""

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title='', data=user_input)
        options = self.config_entry.options
        api = self.hass.data.get(DOMAIN, {}).get(
            self.config_entry.entry_id, {}).get('api')
        choices = {}
        found = '-'
        if api is not None:
            all_api = getattr(api, 'all_appliances', None) or api.get_all_appliances() or []
            choices = {str(a.get_gwid()): f"{a.get_name()} ({a.get_model()})"
                       for a in all_api}
            found = local_summary(api)
        devices = options.get(CONF_DEVICES, list(choices))
        return self.async_show_form(
            step_id='init',
            data_schema=vol.Schema({
                vol.Optional(CONF_LOCAL_CONTROL,
                             default=options.get(CONF_LOCAL_CONTROL, True)): bool,
                vol.Optional(CONF_CONTROL,
                             default=options.get(CONF_CONTROL, CONTROL_HYBRID)):
                    SelectSelector(SelectSelectorConfig(options=[CONTROL_HYBRID, CONTROL_LAN], translation_key=CONF_CONTROL)),
                vol.Optional(CONF_LOCAL_HOSTS,
                             default=options.get(CONF_LOCAL_HOSTS, '')): str,
                vol.Optional(CONF_CLOUD_ONLY,
                             default=options.get(CONF_CLOUD_ONLY, [])):
                    cv.multi_select(choices),
                vol.Optional(CONF_DEVICES, default=devices):
                    cv.multi_select(choices),
                vol.Optional(CONF_LOCAL_INTERVAL,
                             default=options.get(CONF_LOCAL_INTERVAL,
                                                 DEFAULT_LOCAL_INTERVAL)): INTERVAL,
            }),
            description_placeholders={'found': found},
        )
