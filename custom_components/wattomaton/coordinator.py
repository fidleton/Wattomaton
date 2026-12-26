"""Read Home Assistant telemetry and Recorder history for HME-03 sensors."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .configuration import InputConfiguration
from .load import LoadForecastInterval, async_fetch_recorder_load_history, build_load_forecast
from .phase import PHASES, PassivePhaseDetector, Phase
from .prices import PriceDataError
from .telemetry import (
    EntityReading,
    PowerReading,
    make_phase_observation,
    normalize_homewizard_phases,
    normalize_power_reading,
)

_LOGGER = logging.getLogger(__name__)
POLL_INTERVAL = timedelta(seconds=5)
LOAD_REFRESH_INTERVAL = timedelta(minutes=15)
FORECAST_HORIZON = timedelta(hours=24)


class WattomatonCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Refresh selected read-only entities and build a history-derived load view."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        configuration: InputConfiguration,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Wattomaton inputs",
            update_interval=POLL_INTERVAL,
        )
        self.configuration = configuration
        self.phase_detector = PassivePhaseDetector()
        self._last_load_refresh: datetime | None = None
        self._load_forecast: list[LoadForecastInterval] = []
        self._load_error: str | None = "Household load history has not been read yet"
        self._load_source_resolution: str | None = None

    async def _async_update_data(self) -> dict[str, Any]:
        """Read current power states, infer phase passively, and refresh load data.

        This refresh path reads entity states and Recorder statistics only. It
        has no device provider and cannot issue a battery power command.
        """
        now = datetime.now(timezone.utc)
        phase_readings: dict[Phase, PowerReading] = {}
        battery_power: PowerReading | None = None
        telemetry_error: str | None = None
        try:
            battery_power = normalize_power_reading(
                self._entity_reading(self.configuration.battery_ac_power_entity),
                now=now,
                label="Battery AC power",
            )
            raw_phases: dict[Phase, EntityReading] = {
                phase: self._entity_reading(self.configuration.phase_entities[phase])
                for phase in PHASES
            }
            phase_readings = normalize_homewizard_phases(raw_phases, now=now)
            observation = make_phase_observation(battery_power, phase_readings)
            detected_phase = self.phase_detector.observe(observation, now=now)
        except (PriceDataError, KeyError, TypeError) as err:
            telemetry_error = str(err)
            self.phase_detector.invalidate()
            detected_phase = None
            # Keep each fresh P1 reading visible even when another phase or the
            # battery sample is invalid; unavailable values remain unavailable.
            for phase in PHASES:
                try:
                    phase_readings[phase] = normalize_power_reading(
                        self._entity_reading(self.configuration.phase_entities[phase]),
                        now=now,
                        label=f"HomeWizard {phase}",
                    )
                except (PriceDataError, KeyError, TypeError):
                    pass

        await self._refresh_load_if_due(now)
        return {
            "observed_at": now,
            "battery_power_w": battery_power.power_w if battery_power else None,
            "phase_power_w": {
                phase: reading.power_w for phase, reading in phase_readings.items()
            },
            "detected_phase": detected_phase,
            "telemetry_error": telemetry_error,
            "load_forecast_kwh": self._current_load_forecast(now),
            "load_resolution": self._load_source_resolution,
            "load_error": self._load_error,
        }

    def _entity_reading(self, entity_id: str) -> EntityReading:
        """Copy state/unit/timestamp fields without modifying the source entity."""
        state = self.hass.states.get(entity_id)
        if state is None:
            raise PriceDataError(f"Selected entity {entity_id} is unavailable")
        unit = state.attributes.get("unit_of_measurement")
        return EntityReading(
            state=state.state,
            unit=unit if isinstance(unit, str) else None,
            last_updated=state.last_updated,
        )

    async def _refresh_load_if_due(self, now: datetime) -> None:
        """Read Recorder history at startup and at most once per 15 minutes."""
        if (
            self._last_load_refresh is not None
            and now - self._last_load_refresh < LOAD_REFRESH_INTERVAL
        ):
            return
        self._last_load_refresh = now
        start = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
        end = start + FORECAST_HORIZON
        try:
            history = await async_fetch_recorder_load_history(
                self.hass,
                entity_id=self.configuration.household_load_entity,
                horizon_start=start,
                timezone_name=self.hass.config.time_zone,
            )
            self._load_forecast = build_load_forecast(
                history,
                horizon_start=start,
                horizon_end=end,
                timezone_name=self.hass.config.time_zone,
            )
            self._load_source_resolution = self._load_forecast[0].source_resolution
            self._load_error = None
        except (PriceDataError, KeyError, RuntimeError, ValueError) as err:
            self._load_forecast = []
            self._load_source_resolution = None
            self._load_error = str(err)

    def _current_load_forecast(self, now: datetime) -> float | None:
        """Report the forecast for the current UTC quarter-hour, if available."""
        if not self._load_forecast:
            return None
        slot = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
        for item in self._load_forecast:
            if item.timestamp == slot:
                return item.load_kwh
        return None
