"""Switches for appliance features (sleep, nanoeX, ECONAVI, boost, ...)."""
from homeassistant.components.switch import SwitchEntity

from .entity_feature import PanasonicFeatureEntity, feature_entities


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(feature_entities(hass, entry, 'switch', PanasonicFeatureSwitch))


class PanasonicFeatureSwitch(PanasonicFeatureEntity, SwitchEntity):

    @property
    def is_on(self):
        return self._value

    async def async_turn_on(self, **kwargs):
        await self._async_write(True)

    async def async_turn_off(self, **kwargs):
        await self._async_write(False)
