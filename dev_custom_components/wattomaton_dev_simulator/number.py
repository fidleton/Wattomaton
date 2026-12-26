"""UI controls for changing development-only simulated power readings."""

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfPower
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN, SimulatorCoordinator


@dataclass(frozen=True)
class ControlDescription:
    """Describe one number control and the sensor reading it updates."""

    key: str
    name: str


CONTROLS = (
    ControlDescription("battery_power_w", "Set Test Battery Power"),
    ControlDescription("l1_power_w", "Set Test P1 L1 Power"),
    ControlDescription("l2_power_w", "Set Test P1 L2 Power"),
    ControlDescription("l3_power_w", "Set Test P1 L3 Power"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add four bounded number controls for the simulated power values."""
    coordinator: SimulatorCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        SimulatedPowerControl(coordinator, description) for description in CONTROLS
    )


class SimulatedPowerControl(CoordinatorEntity[SimulatorCoordinator], NumberEntity):
    """Update one local test reading without calling an HA service or device API."""

    _attr_has_entity_name = False
    _attr_native_min_value = -5000
    _attr_native_max_value = 5000
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_mode = NumberMode.BOX

    def __init__(
        self, coordinator: SimulatorCoordinator, description: ControlDescription
    ) -> None:
        super().__init__(coordinator, context=description.key)
        self._description = description
        self._attr_name = description.name
        self._attr_unique_id = f"control_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "simulated_home")},
            name="Wattomaton Test Home",
            manufacturer="Wattomaton",
            model="Development simulator",
        )

    @property
    def native_value(self) -> int:
        """Return the current value for this control in watts."""
        return self.coordinator.data[self._description.key]

    async def async_set_native_value(self, value: float) -> None:
        """Change only the local test coordinator and refresh related entities."""
        self.coordinator.set_reading(self._description.key, int(value))
