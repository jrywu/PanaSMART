"""Selects for appliance features (horizontal vane, display)."""
from homeassistant.components.select import SelectEntity

from .entity_feature import PanasonicFeatureEntity, feature_entities


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(feature_entities(hass, entry, 'select', PanasonicFeatureSelect))


class PanasonicFeatureSelect(PanasonicFeatureEntity, SelectEntity):

    def __init__(self, coordinator, appliance, feature):
        super().__init__(coordinator, appliance, feature)
        self._choices = appliance.get_feature_options(feature)
        self._attr_options = [label for _, label in self._choices]

    @property
    def current_option(self):
        raw = self._api.get_feature_raw(self._feature)
        for value, label in self._choices:
            if value == raw:
                return label
        return None

    async def async_select_option(self, option):
        for value, label in self._choices:
            if label == option:
                await self._async_write(value)
                return
