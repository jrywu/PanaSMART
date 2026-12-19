"""Buttons for appliance features (filter cleaned)."""
from homeassistant.components.button import ButtonEntity

from .entity_feature import PanasonicFeatureEntity, feature_entities


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(feature_entities(hass, entry, 'button', PanasonicFeatureButton))


class PanasonicFeatureButton(PanasonicFeatureEntity, ButtonEntity):

    async def async_press(self):
        await self._async_write()
        await self.coordinator.async_request_refresh()
