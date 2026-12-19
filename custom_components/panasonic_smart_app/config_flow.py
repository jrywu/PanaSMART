"""Config flow for the Daikin platform."""
import asyncio
import logging

from aiohttp import ClientError
from async_timeout import timeout

from homeassistant import config_entries
from homeassistant.const import CONF_USERNAME, CONF_PASSWORD, CONF_HOST
import homeassistant.helpers.config_validation as cv
import voluptuous as vol

from homeassistant.core import callback

from .const import (
    CONF_LOCAL_CONTROL, CONF_LOCAL_HOSTS, CONF_LOCAL_INTERVAL,
    DEFAULT_LOCAL_INTERVAL, DOMAIN)

_LOGGER = logging.getLogger(__name__)


@config_entries.HANDLERS.register(DOMAIN)
class panaSMARTCongfiFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Options: local LAN control."""
        return PanaSMARTOptionsFlow()

    async def async_step_user(self, user_input=None):
        """User initiated config flow."""
        if user_input is None:
            return self.async_show_form(
                step_id=config_entries.SOURCE_USER,
                data_schema=vol.Schema({
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): str,
                    vol.Optional(CONF_HOST,
                                 default='ems2.panasonic.com.tw'): str,
                })
            )
        #return await self.async_abort(reason='already_configure')
        return await self.async_step_import(user_input)

    async def async_step_import(self, config):
        """Import a config entry."""
        _LOGGER.debug("panasonic_ac_saa4.async_step_import():")
        for entry in self._async_current_entries():
            if entry.title == 'PanaSMART':
                _LOGGER.debug("panasonic_ac_saa4.async_step_import(): \
                              config entry exist!!")
                return self.async_abort(reason='already_configured')
        _LOGGER.debug("panasonic_ac_saa4.async_step_import(): creating \
                      new config entry")
        return self.async_create_entry(title='PanaSMART', data=config)

    async def async_step_discovery(self, user_input):
        """Initialize step from discovery."""
        pass


class PanaSMARTOptionsFlow(config_entries.OptionsFlow):
    """Local LAN control options."""

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title='', data=user_input)
        options = self.config_entry.options
        return self.async_show_form(
            step_id='init',
            data_schema=vol.Schema({
                vol.Optional(CONF_LOCAL_CONTROL,
                             default=options.get(CONF_LOCAL_CONTROL, True)): bool,
                vol.Optional(CONF_LOCAL_HOSTS,
                             default=options.get(CONF_LOCAL_HOSTS, '')): str,
                vol.Optional(CONF_LOCAL_INTERVAL,
                             default=options.get(CONF_LOCAL_INTERVAL, DEFAULT_LOCAL_INTERVAL)):
                    vol.All(vol.Coerce(int), vol.Range(min=10, max=300)),
            }),
        )
