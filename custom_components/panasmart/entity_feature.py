"""Entities for the library's extra features (sleep, ECONAVI, filter, ...).

The library says which features an appliance has and how to read and write
them (pypanasmart.features); these classes only show them.
"""
import logging

from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DATA_COORDINATOR, DOMAIN

_LOGGER = logging.getLogger(__name__)

CATEGORIES = {
    'config': EntityCategory.CONFIG,
    'diagnostic': EntityCategory.DIAGNOSTIC,
}


def feature_entities(hass, entry, platform, cls):
    """One cls entity per appliance feature shown on this platform."""
    coordinator = hass.data[DOMAIN][entry.entry_id][DATA_COORDINATOR]
    entities = []
    for appliance in coordinator.data["appliances"].values():
        for feature in appliance.get_features():
            if feature.platform == platform:
                entities.append(cls(coordinator, appliance, feature))
    return entities


class PanasonicFeatureEntity(CoordinatorEntity):
    """Base for one feature of one appliance."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, appliance, feature):
        super().__init__(coordinator)
        self._appliance_id = appliance.get_id()
        self._feature = feature
        self._attr_translation_key = feature.key
        self._attr_unique_id = f"{appliance.get_id()}.{feature.key}"
        self._attr_icon = feature.icon
        self._attr_entity_category = CATEGORIES.get(feature.category)
        self._attr_device_info = {
            "identifiers": {(DOMAIN, appliance.get_id())},
            "name": appliance.get_name(),
            "manufacturer": "Panasonic",
            "model": appliance.get_model(),
        }

    @property
    def _api(self):
        return self.coordinator.data["appliances"][self._appliance_id]

    @property
    def available(self):
        return (self.coordinator.last_update_success
                and self._appliance_id in self.coordinator.data["appliances"])

    @property
    def _value(self):
        return self._api.get_feature_value(self._feature)

    async def _async_write(self, value=None):
        try:
            ok = await self._api.async_set_feature(self._feature, value)
        except ValueError as err:
            raise HomeAssistantError(
                str(err), translation_domain=DOMAIN,
                translation_key="invalid_value",
                translation_placeholders={"feature": self._feature.key,
                                          "error": str(err)}) from err
        if not ok:
            raise HomeAssistantError(
                f"{self._api.get_name()} did not accept {self._feature.key}",
                translation_domain=DOMAIN, translation_key="write_rejected",
                translation_placeholders={"device": self._api.get_name(),
                                          "feature": self._feature.key})
        self.async_write_ha_state()
