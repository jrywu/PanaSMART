"""Numbers for appliance features (on/off timers)."""
from homeassistant.components.number import NumberEntity, NumberMode

from .entity_feature import PanasonicFeatureEntity, feature_entities


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(feature_entities(hass, entry, 'number', PanasonicFeatureNumber))


class PanasonicFeatureNumber(PanasonicFeatureEntity, NumberEntity):

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, appliance, feature):
        super().__init__(coordinator, appliance, feature)
        low, high = appliance.get_feature_range(feature)
        self._attr_native_min_value = low
        self._attr_native_max_value = high
        self._attr_native_step = 1
        self._attr_native_unit_of_measurement = feature.unit

    @property
    def native_value(self):
        return self._value

    async def async_set_native_value(self, value):
        await self._async_write(value)
