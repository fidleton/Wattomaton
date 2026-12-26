"""Validate and normalize live Home Assistant power and battery entity states."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Literal, Mapping

from .phase import PHASES, Phase, PhaseInputError, PhaseObservation
from .prices import PriceDataError


MAX_TELEMETRY_AGE = timedelta(seconds=30)


@dataclass(frozen=True)
class EntityReading:
    """Capture the state and unit metadata needed for safe normalization."""

    state: str
    unit: str | None
    last_updated: datetime


@dataclass(frozen=True)
class PowerReading:
    """Represent fresh normalized power in watts with its source timestamp."""

    timestamp: datetime
    power_w: float


@dataclass(frozen=True)
class BatteryTelemetry:
    """Expose normalized telemetry without claiming unknown device mappings."""

    observed_at: datetime
    soc_percent: float
    ac_power_w: float
    charge_limit_w: float
    discharge_limit_w: float
    minimum_soc_reserve_percent: float | None


@dataclass(frozen=True)
class LiveEnergyMeasurement:
    """Represent measured load or PV energy over one requested interval."""

    timestamp: datetime
    energy_kwh: float


def normalize_power_reading(
    reading: EntityReading,
    *,
    now: datetime,
    label: str,
    sign: Literal[-1, 1] = 1,
) -> PowerReading:
    """Validate an HA power entity, accepting W/kW and preserving sign rules."""
    timestamp = _fresh_utc(reading.last_updated, now, label)
    value = _state_number(reading.state, label)
    unit = reading.unit.strip().lower() if isinstance(reading.unit, str) else None
    if unit in {"w", "watt", "watts"}:
        power_w = value
    elif unit in {"kw", "kilowatt", "kilowatts"}:
        power_w = value * 1000
    else:
        raise PriceDataError(f"{label} power unit must be W or kW")
    return PowerReading(timestamp, power_w * sign)


def normalize_homewizard_phases(
    readings: Mapping[Phase, EntityReading], *, now: datetime
) -> dict[Phase, PowerReading]:
    """Validate all three fresh P1 active-power entities without sign changes."""
    if set(readings) != set(PHASES):
        raise PriceDataError("HomeWizard L1/L2/L3 power entities are all required")
    return {
        phase: normalize_power_reading(
            readings[phase], now=now, label=f"HomeWizard {phase}"
        )
        for phase in PHASES
    }


def integrate_live_power(
    reading: PowerReading, *, duration: timedelta, label: str
) -> LiveEnergyMeasurement:
    """Integrate a fresh non-negative mean-power reading into interval kWh."""
    if duration <= timedelta(0):
        raise PriceDataError(f"{label} interval duration must be positive")
    if not math.isfinite(reading.power_w) or reading.power_w < 0:
        raise PriceDataError(f"{label} power must be finite and non-negative")
    energy_kwh = reading.power_w * duration.total_seconds() / 3_600_000
    return LiveEnergyMeasurement(reading.timestamp, energy_kwh)


def make_phase_observation(
    battery_power: PowerReading,
    phase_power: Mapping[Phase, PowerReading],
) -> PhaseObservation:
    """Pair normalized battery and P1 values using the frozen 10-second limit."""
    try:
        observation = PhaseObservation(
            battery_timestamp=battery_power.timestamp,
            battery_power_w=battery_power.power_w,
            phase_power_w={phase: phase_power[phase].power_w for phase in PHASES},
            phase_timestamps={phase: phase_power[phase].timestamp for phase in PHASES},
        )
        observation.validate(now=max(
            [battery_power.timestamp, *(phase_power[p].timestamp for p in PHASES)]
        ))
        return observation
    except (KeyError, PhaseInputError, TypeError) as err:
        raise PriceDataError("Battery and HomeWizard readings cannot be paired") from err


def normalize_battery_telemetry(
    *,
    soc: EntityReading,
    ac_power: EntityReading,
    charge_limit: EntityReading,
    discharge_limit: EntityReading,
    minimum_soc_reserve: EntityReading | None,
    now: datetime,
    ac_power_sign: Literal[-1, 1] = 1,
) -> BatteryTelemetry:
    """Normalize selected battery entities and leave an absent reserve explicit.

    The caller must select an entity known to represent grid-side AC power.
    This function does not infer a ZDA2601 property name or convert DC power to
    AC. A missing reserve stays unavailable for setup validation to report.
    """
    state_time = min(
        _fresh_utc(soc.last_updated, now, "Battery SOC"),
        _fresh_utc(ac_power.last_updated, now, "Battery AC power"),
        _fresh_utc(charge_limit.last_updated, now, "Battery charge limit"),
        _fresh_utc(discharge_limit.last_updated, now, "Battery discharge limit"),
    )
    soc_percent = _state_number(soc.state, "Battery SOC")
    if _unit(soc.unit) not in {"%", "percent"} or not 0 <= soc_percent <= 100:
        raise PriceDataError("Battery SOC must be a percentage from 0 to 100")
    power = normalize_power_reading(
        ac_power, now=now, label="Battery AC power", sign=ac_power_sign
    )
    charge_w = _power_limit(charge_limit, now=now, label="Battery charge limit")
    discharge_w = _power_limit(
        discharge_limit, now=now, label="Battery discharge limit"
    )

    reserve: float | None = None
    if minimum_soc_reserve is not None:
        _fresh_utc(minimum_soc_reserve.last_updated, now, "Battery minimum SOC reserve")
        reserve = _state_number(minimum_soc_reserve.state, "Battery minimum SOC reserve")
        if _unit(minimum_soc_reserve.unit) not in {"%", "percent"} or not 0 <= reserve <= 100:
            raise PriceDataError("Battery minimum SOC reserve must be a percentage from 0 to 100")

    return BatteryTelemetry(
        observed_at=min(state_time, power.timestamp),
        soc_percent=soc_percent,
        ac_power_w=power.power_w,
        charge_limit_w=charge_w,
        discharge_limit_w=discharge_w,
        minimum_soc_reserve_percent=reserve,
    )


def _power_limit(reading: EntityReading, *, now: datetime, label: str) -> float:
    """Normalize a non-negative device capability limit in watts."""
    power = normalize_power_reading(reading, now=now, label=label)
    if power.power_w < 0:
        raise PriceDataError(f"{label} must be non-negative")
    return power.power_w


def _state_number(state: str, label: str) -> float:
    """Reject unavailable, malformed, boolean-like, and non-finite states."""
    if not isinstance(state, str):
        raise PriceDataError(f"{label} state must be numeric")
    try:
        value = float(state)
    except ValueError as err:
        raise PriceDataError(f"{label} state is unavailable or malformed") from err
    if not math.isfinite(value):
        raise PriceDataError(f"{label} state must be finite")
    return value


def _unit(value: str | None) -> str | None:
    """Normalize a unit string for percentage comparisons."""
    return value.strip().lower() if isinstance(value, str) else None


def _fresh_utc(timestamp: datetime, now: datetime, label: str) -> datetime:
    """Require aware, non-future telemetry no older than 30 seconds."""
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise PriceDataError(f"{label} timestamp must be timezone-aware")
    if now.tzinfo is None or now.utcoffset() is None:
        raise PriceDataError("Current time must be timezone-aware")
    normalized = timestamp.astimezone(timezone.utc)
    age = now.astimezone(timezone.utc) - normalized
    if age < timedelta(0) or age > MAX_TELEMETRY_AGE:
        raise PriceDataError(f"{label} reading is stale or from the future")
    return normalized
