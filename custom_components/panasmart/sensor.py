"""Support for Panasonic AC sensors."""
import logging

from homeassistant.const import (
    CONF_ICON, CONF_NAME, CONF_TYPE, CONF_DEVICE_CLASS, UnitOfEnergy,
    UnitOfTemperature)
from homeassistant.components.sensor import (
    RestoreSensor,
    SensorEntity,
    SensorStateClass)
from homeassistant.components.sensor.const import SensorDeviceClass
from homeassistant.helpers.restore_state import RestoreEntity, RestoredExtraData
from homeassistant.util.unit_system import UnitSystem
from homeassistant.components.climate.const import (
     ATTR_CURRENT_HUMIDITY)
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.components.sensor import SensorStateClass as _StateClass

from .entity_feature import PanasonicFeatureEntity, feature_entities

from .const import (
    DATA_COORDINATOR,
    DOMAIN,
    ATTR_INSIDE_TEMPERATURE,
    ATTR_TARGET_TEMPERATURE,
    ATTR_OUTSIDE_TEMPERATURE,
    ATTR_TARGET_HUMIDITY,
    SENSOR_TYPE_TEMPERATURE,
    SENSOR_TYPE_HUMIDITY,
    CLIMATE_SENSOR_TYPES,
    DEHUMI_SENSOR_TYPES)

_LOGGER = logging.getLogger(__name__)

METER_STATE_KEY = "panasonic_meter"




async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Panasonic climate temperature sensors based on config_entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id][DATA_COORDINATOR]
    entities = []
    for appliance in coordinator.data["appliances"].values():
        entities.append(PanasonicEnergyMeterSensor(coordinator, appliance))
        device_type = appliance.get_device_type()
        sensor_type = None
        if device_type == 1: #AC
            sensor_type = CLIMATE_SENSOR_TYPES
        elif device_type == 4: #dehumidifier
            sensor_type = DEHUMI_SENSOR_TYPES
        if sensor_type is not None:
            entities.extend([
                PanasonicClimateSensor(coordinator, appliance, sensor, hass.config.units)
                for sensor in sensor_type])
    entities.extend(feature_entities(hass, entry, 'sensor', PanasonicFeatureSensor))
    async_add_entities(entities)


SAMPLES_STATE_KEY = "samples_state"
SAMPLE_NAMES = {
    ATTR_INSIDE_TEMPERATURE: 'inside_temperature',
    ATTR_OUTSIDE_TEMPERATURE: 'outside_temperature',
    ATTR_CURRENT_HUMIDITY: 'humidity',
}

class PanasonicClimateSensor(CoordinatorEntity, SensorEntity, RestoreEntity):
    _attr_has_entity_name = True
    """Representation of a Sensor."""

    def __init__(self, coordinator, api, monitored_state, units:UnitSystem, name=None)->None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._appliance_id = api.get_id()
        self.device_type = api.get_device_type()
        if self.device_type == 1: #AC
            self._sensor = CLIMATE_SENSOR_TYPES.get(monitored_state)
        elif self.device_type == 4: #AC
            self._sensor = DEHUMI_SENSOR_TYPES.get(monitored_state)
        if name is None:
            name = self._api.get_name()
        self._name = self._sensor[CONF_NAME]
        self._attr_translation_key = self._sensor['translation_key']
        self._id = "{}.{}".format(api.get_id(), monitored_state)
        self._device_attribute = monitored_state

        self._attr_state_class = SensorStateClass.MEASUREMENT
        if self._sensor[CONF_TYPE] == SENSOR_TYPE_TEMPERATURE:
            # The appliance reports Celsius; HA converts for display.
            self._unit_of_measurement = UnitOfTemperature.CELSIUS
        elif self._sensor[CONF_TYPE] == SENSOR_TYPE_HUMIDITY:
            self._unit_of_measurement = '%'
        _LOGGER.debug("panasonic_saa4.PanasonicClimateSensor._name=%s."
            ,self._name)

    @property
    def _api(self):
        """Return the cached appliance from the coordinator."""
        return self.coordinator.data["appliances"][self._appliance_id]

    @property
    def available(self):
        """Return if the device is available."""
        return (
            self.coordinator.last_update_success
            and self._appliance_id in self.coordinator.data["appliances"]
        )

    @property
    def _sample_name(self):
        """Library name of the averaged value, or None."""
        return SAMPLE_NAMES.get(self._device_attribute)

    async def async_added_to_hass(self):
        """Put the readings from before a restart back into the average."""
        await super().async_added_to_hass()
        if self._sample_name is None:
            return
        extra = await self.async_get_last_extra_data()
        if extra is None:
            return
        state = extra.as_dict().get(SAMPLES_STATE_KEY)
        if state and self._api.restore_samples(self._sample_name, state):
            self.async_write_ha_state()

    @property
    def extra_restore_state_data(self):
        """Store the recent readings of the averaged value."""
        if self._sample_name is None:
            return None
        return RestoredExtraData({
            SAMPLES_STATE_KEY: self._api.get_samples_state(self._sample_name)})

    def get(self, key):
        """Retrieve device settings from API library cache."""
        value = None

        if key == ATTR_INSIDE_TEMPERATURE:
            value = self._api.get_inside_temperature_average()
        elif key == ATTR_OUTSIDE_TEMPERATURE:
            value = self._api.get_outside_temperature_average()
        elif key == ATTR_TARGET_TEMPERATURE:
            value = self._api.get_target_temperature()
        elif key == ATTR_CURRENT_HUMIDITY:
            value = self._api.get_current_humidity_average()
        elif key == ATTR_TARGET_HUMIDITY:
            value = self._api.get_target_humidity()
        else:
            _LOGGER.warning("Invalid value requested for key %s", key)
        return value

    @property
    def unique_id(self):
        """Return a unique ID."""
        return self._id
    @property
    def icon(self):
        """Icon to use in the frontend, if any."""
        return self._sensor[CONF_ICON]


    @property
    def native_value(self):
        """Return the state of the sensor."""
        return self.get(self._device_attribute)

    @property
    def device_class(self):
        """Return the class of this device, from component DEVICE_CLASSES."""
        return self._sensor[CONF_DEVICE_CLASS]

    @property
    def native_unit_of_measurement(self):
        """Return the unit of measurement."""
        return self._unit_of_measurement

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


class PanasonicEnergyMeterSensor(CoordinatorEntity, RestoreSensor):
    _attr_has_entity_name = True
    """Representation of a Panasonic energy meter sensor."""

    def __init__(self, coordinator, api)->None:
        """Initialize the energy meter sensor."""
        super().__init__(coordinator)
        self._appliance_id = api.get_id()
        self._name = "Energy"
        self._attr_translation_key = "energy"
        self._id = "{}.energy_kwh".format(api.get_id())

    @property
    def _api(self):
        """Return the cached appliance from the coordinator."""
        return self.coordinator.data["appliances"][self._appliance_id]

    async def async_added_to_hass(self):
        """Restore the meter (value, last counter and hourly log)."""
        await super().async_added_to_hass()
        energy_kwh = None
        restored_data = await self.async_get_last_sensor_data()
        if (restored_data is not None and
                restored_data.native_unit_of_measurement in (
                    None, UnitOfEnergy.KILO_WATT_HOUR)):
            energy_kwh = restored_data.native_value
        state = None
        extra = await self.async_get_last_extra_data()
        if extra is not None:
            state = extra.as_dict().get(METER_STATE_KEY)
        if self._api.restore_energy(energy_kwh, state):
            self.async_write_ha_state()

    @property
    def extra_restore_state_data(self):
        """Store the sensor value plus the library's meter state."""
        data = super().extra_restore_state_data.as_dict()
        data[METER_STATE_KEY] = self._api.get_energy_state()
        return RestoredExtraData(data)

    @property
    def unique_id(self):
        """Return a unique ID."""
        return self._id


    @property
    def native_value(self):
        """Lifetime energy in kWh, from the library."""
        return self._api.get_energy_kwh()

    @property
    def extra_state_attributes(self):
        """Where the energy comes from and the last two hours."""
        return {
            "source": self._api.get_energy_source(),
            "this_hour_kwh": self._api.get_energy_hour_kwh(0),
            "last_hour_kwh": self._api.get_energy_hour_kwh(1),
            "today_kwh": self._api.get_energy_today_kwh(),
        }

    @property
    def native_unit_of_measurement(self):
        """Return kWh as the native unit."""
        return UnitOfEnergy.KILO_WATT_HOUR

    @property
    def device_class(self):
        """Return the Home Assistant energy device class."""
        return SensorDeviceClass.ENERGY

    @property
    def state_class(self):
        """Return total-increasing state class for Energy Dashboard."""
        return SensorStateClass.TOTAL_INCREASING

    @property
    def available(self):
        """Available once the library has a meter value."""
        return (self.coordinator.last_update_success
                and self._api.get_energy_kwh() is not None)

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


class PanasonicFeatureSensor(PanasonicFeatureEntity, SensorEntity):
    """A read-only feature value (power, current, error code, ...)."""

    def __init__(self, coordinator, appliance, feature):
        super().__init__(coordinator, appliance, feature)
        self._attr_native_unit_of_measurement = feature.unit
        if feature.device_class == 'enum':
            # Option keys from the library, translated in strings.json.
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = list(dict.fromkeys(
                (feature.options or {}).values()))
        elif feature.device_class:
            self._attr_device_class = SensorDeviceClass(feature.device_class)
            self._attr_state_class = _StateClass(
                feature.extra.get('state_class', 'measurement'))

    @property
    def native_value(self):
        return self._value
