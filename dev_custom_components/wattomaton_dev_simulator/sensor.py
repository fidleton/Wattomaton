"""Read-only simulated battery and HomeWizard-style phase sensors."""

from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DOMAIN, SimulatorCoordinator


@dataclass(frozen=True)
class ReadingDescription:
    """Describe one simulated power reading and its stable key."""

    key: str
    name: str


READINGS = (
    ReadingDescription("battery_power_w", "Test Battery Power"),
    ReadingDescription("l1_power_w", "Test P1 L1 Power"),
    ReadingDescription("l2_power_w", "Test P1 L2 Power"),
    ReadingDescription("l3_power_w", "Test P1 L3 Power"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the four power sensors backed by this entry's local coordinator."""
    coordinator: SimulatorCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        SimulatedPowerSensor(coordinator, description) for description in READINGS
    )


class SimulatedPowerSensor(CoordinatorEntity[SimulatorCoordinator], SensorEntity):
    """Expose a coordinator reading as a Home Assistant power sensor."""

    _attr_has_entity_name = False
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    def __init__(
        self, coordinator: SimulatorCoordinator, description: ReadingDescription
    ) -> None:
        super().__init__(coordinator, context=description.key)
        self._description = description
        self._attr_name = description.name
        self._attr_unique_id = description.key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "simulated_home")},
            name="Wattomaton Test Home",
            manufacturer="Wattomaton",
            model="Development simulator",
        )

    @property
    def native_value(self) -> int:
        """Return the signed simulated battery or grid reading in watts."""
        return self.coordinator.data[self._description.key]
