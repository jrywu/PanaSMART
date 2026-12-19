"""Support for the Pansonic HVAC with SAA4 gateway."""
import logging

from homeassistant.components.climate import PLATFORM_SCHEMA, ClimateEntity
from homeassistant.components.climate.const import (
    ClimateEntityFeature,
    ATTR_CURRENT_TEMPERATURE,
    ATTR_FAN_MODES,
    ATTR_FAN_MODE,
    ATTR_PRESET_MODES,
    ATTR_PRESET_MODE,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_HVAC_MODES,
    ATTR_HVAC_MODE,
    ATTR_SWING_MODES,
    ATTR_SWING_MODE,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    ATTR_TARGET_TEMP_STEP,
    )
from homeassistant.const import (
    ATTR_TEMPERATURE, UnitOfTemperature, PRECISION_WHOLE)
from homeassistant.helpers.temperature import display_temp as show_temp
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import (
    DATA_COORDINATOR,
    DOMAIN,
    HA_STATE_TO_PANA,
    PANA_TO_HA_STATE,
    )

_LOGGER = logging.getLogger(__name__)


def _normalize_ha_string(value):
    """Normalize HA service/display strings without changing non-ASCII labels."""
    if value is None:
        return None
    if hasattr(value, "value"):
        value = value.value
    value = str(value).strip()
    if value.isascii():
        return value.lower().replace("_", " ")
    return value


def _resolve_supported_mode(value, supported_modes):
    """Return a supported canonical mode from an HA value."""
    if supported_modes is None:
        return None
    if value in supported_modes:
        return value
    normalized = _normalize_ha_string(value)
    if normalized in supported_modes:
        return normalized
    return None


async def async_setup_platform(
        hass, config, async_add_entities, discovery_info=None):
    """Old way of setting up the platform.

    Can only be called when a user accidentally mentions the platform in their
    config. But even in that case it would have been ignored.
    """
    pass


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Panasonic climate based on config_entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id][DATA_COORDINATOR]
    async_add_entities([
        PanasonicClimate(coordinator, appliance)
        for appliance in coordinator.data["appliances"].values()
        if appliance.get_device_type() == 1
    ])



class PanasonicClimate(CoordinatorEntity, ClimateEntity):
    _attr_has_entity_name = True
    """Representation of a Panasonic HVAC."""

    def __init__(self, coordinator, api):
        """Initialize the climate device."""
        super().__init__(coordinator)
        self._appliance_id = api.get_id()
        self.device_type = self._api.get_device_type()
        self._supported_features = ClimateEntityFeature.FAN_MODE \
            | ClimateEntityFeature.SWING_MODE | ClimateEntityFeature.TARGET_TEMPERATURE \
            | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        self._enable_turn_on_off_backwards_compatibility = False

    @property
    def _api(self):
        """Return the cached appliance from the coordinator."""
        return self.coordinator.data["appliances"][self._appliance_id]

    @property
    def supported_features(self):
        """Return the list of supported features."""
        return self._supported_features

    @property
    def state_attributes(self):
        """Return the optional state attributes."""
        data = {
            ATTR_FAN_MODE: self.fan_mode,
            ATTR_SWING_MODE: self.swing_mode,
            }

        data[ATTR_CURRENT_TEMPERATURE] = show_temp(
                self.hass,
                self.native_current_temperature,
                self.native_temperature_unit,
                self.precision,
                )
        data[ATTR_TEMPERATURE] = show_temp(
                self.hass,
                self.native_target_temperature,
                self.native_temperature_unit,
                self.precision,
                )

        return data

    @property
    def capability_attributes(self):
        """Return the capability attributes."""

        data = {
                ATTR_HVAC_MODES: self.hvac_modes,
                ATTR_FAN_MODES: self.fan_modes,
                ATTR_SWING_MODES: self.swing_modes,
                }

        data[ATTR_MAX_TEMP] = show_temp(
                self.hass,
                self.max_temp,
                self.native_temperature_unit,
                self.precision,
                )
        data[ATTR_MIN_TEMP] = show_temp(
                self.hass,
                self.min_temp,
                self.native_temperature_unit,
                self.precision,
                )
        data[ATTR_TARGET_TEMP_STEP] = self.target_temperature_step

        return data

    @property
    def precision(self):
        """Return the precision of the system."""
        return PRECISION_WHOLE

    @property
    def name(self):
        """The main entity takes the device's name."""
        return None

    @property
    def unique_id(self):
        """Return a unique ID."""
        return self._api.get_id()

    @property
    def available(self):
        """Return if the device is available."""
        return (
            self.coordinator.last_update_success
            and self._appliance_id in self.coordinator.data["appliances"]
        )

    @property
    def native_temperature_unit(self):
        """Return the unit of measurement which this thermostat uses."""
        return UnitOfTemperature.CELSIUS

    @property
    def native_current_temperature(self):
        """Return the current temperature."""
        return self._api.get_inside_temperature()

    @property
    def native_target_temperature(self):
        """Return the temperature we try to reach."""
        if self.device_type == 1:#AC
            return self._api.get_target_temperature()
        else:
            return None

    @property
    def target_temperature_step(self):
        """Return the supported step of target temperature."""
        return 1

    @property
    def max_temp(self):
        """Return the maximum temperature."""
        if self.device_type == 1:#AC
            return self._api.get_temp_max()
        else:
            return 0

    @property
    def min_temp(self):
        """Return the minimum temperature."""
        if self.device_type == 1:#AC
            return self._api.get_temp_min()
        else:
            return 0


    async def async_set_temperature(self, **kwargs):
        """Set new target temperature."""
        if ATTR_TEMPERATURE not in kwargs:
            return
        temperature = int(kwargs.get(ATTR_TEMPERATURE))
        _LOGGER.debug(
            "async_set_temperature() temperature = %s", temperature)
        try:
            return await self._api.set_target_temperature(temperature)
        finally:
            await self.coordinator.async_request_forced_refresh()

    @property
    def preset_mode(self):
        """Return current preset mode."""
        mode = self._api.get_preset_mode()
        _LOGGER.debug("climate.preset_ mode() = %s", mode)
        return mode

    @property
    def hvac_mode(self):
        """Return current operation ie. heat, cool, idle."""
        mode = self._api.get_operation_mode()
        _LOGGER.debug("climate.current_mode() = %s", mode)
        if mode in PANA_TO_HA_STATE:
            return PANA_TO_HA_STATE[mode]
        return None

    @property
    def preset_modes(self):
        """Return the list of available preset modes."""
        return self._api.get_preset_mode_list()

    @property
    def hvac_modes(self):
        """Return the list of available operation modes."""
        pana_list = self._api.get_operation_mode_list()
        ha_list = []
        for mode in pana_list:
            if mode in PANA_TO_HA_STATE:
                ha_list.append(PANA_TO_HA_STATE.get(mode))
        return ha_list


    async def async_turn_on(self):
        """Turn device on."""
        try:
            return await self._api.set_power('on')
        finally:
            await self.coordinator.async_request_forced_refresh()

    async def async_turn_off(self):
        """Turn device off."""
        try:
            return await self._api.set_power('off')
        finally:
            await self.coordinator.async_request_forced_refresh()

    async def async_set_preset_mode(self, preset_mode):
        """Set preset mode."""
        _LOGGER.debug(
            "climate.async_set_preset_mode() mode = %s", preset_mode)
        command = _resolve_supported_mode(
            preset_mode, self._api.get_preset_mode_list())
        if command is None:
            _LOGGER.error(
                "%s async_set_preset_mode() unsupported mode: requested=%s normalized=%s supported=%s",
                self._api.get_name(),
                preset_mode,
                _normalize_ha_string(preset_mode),
                self._api.get_preset_mode_list(),
            )
            return
        try:
            return await self._api.set_preset_mode(command)
        finally:
            await self.coordinator.async_request_forced_refresh()

    async def async_set_hvac_mode(self, hvac_mode):
        """Set HVAC mode."""
        _LOGGER.debug(
            "climate.async_set_operation_mode() mode = %s", hvac_mode)
        key = hvac_mode.value if hasattr(hvac_mode, "value") else hvac_mode
        command = HA_STATE_TO_PANA.get(key)
        if command is None:
            normalized = _normalize_ha_string(key)
            command = HA_STATE_TO_PANA.get(normalized)
        if command not in self._api.get_operation_mode_list():
            _LOGGER.error(
                "%s async_set_hvac_mode() unsupported mode: requested=%s normalized=%s supported=%s",
                self._api.get_name(),
                hvac_mode,
                command,
                self._api.get_operation_mode_list(),
            )
            return
        try:
            return await self._api.set_operation_mode(command)
        finally:
            await self.coordinator.async_request_forced_refresh()

    @property
    def fan_mode(self):
        """Return the fan setting."""
        return self._api.get_fan_mode()

    async def async_set_fan_mode(self, fan_mode):
        """Set fan mode."""
        _LOGGER.debug("climate.async_set_fan_mode() fan_mode = %s", fan_mode)
        command = _resolve_supported_mode(fan_mode, self._api.get_fan_mode_list())
        if command is None:
            _LOGGER.error(
                "%s async_set_fan_mode() unsupported mode: requested=%s normalized=%s supported=%s",
                self._api.get_name(),
                fan_mode,
                _normalize_ha_string(fan_mode),
                self._api.get_fan_mode_list(),
            )
            return
        try:
            return await self._api.set_fan_mode(command)
        finally:
            await self.coordinator.async_request_forced_refresh()

    @property
    def fan_modes(self):
        """List of available fan modes."""
        return self._api.get_fan_mode_list()

    @property
    def swing_mode(self):
        """Return the fan setting."""
        mode = self._api.get_swing_mode()
        _LOGGER.debug("climate.current_swing_mode() swing_mode = %s", mode)
        return mode

    async def async_set_swing_mode(self, swing_mode):
        """Set new target temperature."""
        command = _resolve_supported_mode(
            swing_mode, self._api.get_swing_mode_list())
        if command is None:
            _LOGGER.error(
                "%s async_set_swing_mode() unsupported mode: requested=%s normalized=%s supported=%s",
                self._api.get_name(),
                swing_mode,
                _normalize_ha_string(swing_mode),
                self._api.get_swing_mode_list(),
            )
            return
        try:
            return await self._api.set_swing_mode(command)
        finally:
            await self.coordinator.async_request_forced_refresh()

    @property
    def swing_modes(self):
        """List of available swing modes."""
        return self._api.get_swing_mode_list()

    @property
    def extra_state_attributes(self):
        """Whether the appliance is reached on the LAN or through the cloud."""
        return {
            "connection": self._api.get_connection(),
            "local_host": self._api.get_local_host(),
        }

    @property
    def device_info(self):
        """Return a device description for device registry."""
        return {
            "identifiers": {(DOMAIN, self._api.get_id())},
            "name": self._api.get_name(),
            "manufacturer": "Panasonic",
            "model": self._api.get_model(),
            "sw_version": "0.0",
        }
