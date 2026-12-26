"""Expose read-only HME-03 telemetry, phase inference, and load forecast."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN
from .coordinator import WattomatonCoordinator


@dataclass(frozen=True)
class PowerDescription:
    """Define one selected signed power reading and its phase identity."""

    phase: str
    name: str


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the telemetry and forecast entities backed by this entry runtime."""
    coordinator: WattomatonCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        BatteryACPowerSensor(coordinator, entry),
        *(GridPhasePowerSensor(coordinator, entry, phase) for phase in ("L1", "L2", "L3")),
        DetectedPhaseSensor(coordinator, entry),
        HouseholdLoadForecastSensor(coordinator, entry),
        InputStatusSensor(coordinator, entry),
    ]
    async_add_entities(entities)


class _WattomatonSensor(CoordinatorEntity[WattomatonCoordinator], SensorEntity):
    """Share stable device metadata and coordinator availability behavior."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WattomatonCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Wattomaton",
            model="Home energy inputs",
        )


class BatteryACPowerSensor(_WattomatonSensor):
    """Expose selected battery grid-side AC power without sending commands."""

    _attr_name = "Battery AC power"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0

    @property
    def unique_id(self) -> str:
        """Use a per-entry stable ID for the configured battery power source."""
        return f"{self.coordinator.config_entry.entry_id}_battery_ac_power"

    @property
    def native_value(self) -> float | None:
        """Return normalized signed AC watts or unavailable when stale."""
        return self.coordinator.data.get("battery_power_w")


class GridPhasePowerSensor(_WattomatonSensor):
    """Expose one signed HomeWizard P1 phase measurement in watts."""

    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(
        self, coordinator: WattomatonCoordinator, entry: ConfigEntry, phase: str
    ) -> None:
        super().__init__(coordinator, entry)
        self._phase = phase
        self._attr_name = f"Grid power {phase}"

    @property
    def unique_id(self) -> str:
        """Use a per-entry stable ID for this selected P1 phase."""
        return f"{self.coordinator.config_entry.entry_id}_grid_{self._phase.lower()}_power"

    @property
    def native_value(self) -> float | None:
        """Return signed grid watts; negative values remain export readings."""
        return self.coordinator.data.get("phase_power_w", {}).get(self._phase)


class DetectedPhaseSensor(_WattomatonSensor):
    """Show a confident passively detected phase or the explicit unknown state."""

    _attr_name = "Detected battery phase"

    @property
    def unique_id(self) -> str:
        """Use a stable per-entry ID for passive phase status."""
        return f"{self.coordinator.config_entry.entry_id}_detected_battery_phase"

    @property
    def native_value(self) -> str:
        """Never guess a phase when evidence is missing or ambiguous."""
        return self.coordinator.data.get("detected_phase") or "unknown"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose caps and the latest telemetry failure for diagnosis."""
        config = self.coordinator.configuration
        return {
            "import_caps_w": config.import_caps_w,
            "export_caps_w": config.export_caps_w,
            "telemetry_error": self.coordinator.data.get("telemetry_error"),
            "observed_at": self.coordinator.data.get("observed_at"),
        }


class HouseholdLoadForecastSensor(_WattomatonSensor):
    """Show the history-derived consumption forecast for the current interval."""

    _attr_name = "Household load forecast"
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_suggested_display_precision = 3

    @property
    def unique_id(self) -> str:
        """Use a stable per-entry ID for the derived load forecast."""
        return f"{self.coordinator.config_entry.entry_id}_household_load_forecast"

    @property
    def native_value(self) -> float | None:
        """Return forecast energy or unavailable while Recorder history is invalid."""
        return self.coordinator.data.get("load_forecast_kwh")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Make the forecast method and history wait/error reason visible."""
        return {
            "source_resolution": self.coordinator.data.get("load_resolution"),
            "history_window_days": 28,
            "load_error": self.coordinator.data.get("load_error"),
        }


class InputStatusSensor(_WattomatonSensor):
    """Summarize input readiness without claiming that a plan is dispatchable."""

    _attr_name = "Input status"

    @property
    def unique_id(self) -> str:
        """Use a stable per-entry ID for the input-validation status."""
        return f"{self.coordinator.config_entry.entry_id}_input_status"

    @property
    def native_value(self) -> str:
        """Report waiting until both live phase telemetry and load data are valid."""
        data = self.coordinator.data
        if data.get("telemetry_error") or data.get("load_error"):
            return "waiting_for_data"
        return "monitoring_inputs"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Show concise independent reasons for live/history input state."""
        return {
            "telemetry_error": self.coordinator.data.get("telemetry_error"),
            "load_error": self.coordinator.data.get("load_error"),
            "market_prices": "not_refreshed_in_this_stage",
            "pv_forecast": "not_refreshed_in_this_stage",
            "last_refresh": self.coordinator.data.get("observed_at"),
        }
