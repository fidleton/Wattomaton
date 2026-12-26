"""Regression tests for live Home Assistant entity-state normalization."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.wattomaton.prices import PriceDataError
from custom_components.wattomaton.telemetry import (
    EntityReading,
    integrate_live_power,
    make_phase_observation,
    normalize_battery_telemetry,
    normalize_homewizard_phases,
    normalize_power_reading,
)


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def _reading(state: str, unit: str, age_seconds: int = 0) -> EntityReading:
    """Build a timestamped entity-state sample close to the test clock."""
    return EntityReading(state, unit, NOW - timedelta(seconds=age_seconds))


def test_power_readings_convert_kw_to_watts_and_keep_explicit_sign() -> None:
    """Power conversion is unit-aware and battery sign normalization is explicit."""
    reading = normalize_power_reading(
        _reading("0.42", "kW"), now=NOW, label="PV", sign=-1
    )

    assert reading.power_w == -420
    assert reading.timestamp == NOW
    energy = integrate_live_power(
        normalize_power_reading(_reading("800", "W"), now=NOW, label="Home load"),
        duration=timedelta(minutes=15),
        label="Home load",
    )
    assert energy.energy_kwh == 0.2


def test_homewizard_requires_all_fresh_phase_values_in_watts() -> None:
    """P1 phase readings retain grid sign and reject missing/stale phases."""
    readings = normalize_homewizard_phases(
        {
            "L1": _reading("100", "W"),
            "L2": _reading("0.8", "kW"),
            "L3": _reading("-25", "W"),
        },
        now=NOW,
    )
    assert {phase: item.power_w for phase, item in readings.items()} == {
        "L1": 100,
        "L2": 800,
        "L3": -25,
    }
    with pytest.raises(PriceDataError, match="all required"):
        normalize_homewizard_phases({"L1": _reading("1", "W")}, now=NOW)
    with pytest.raises(PriceDataError, match="stale"):
        normalize_homewizard_phases(
            {
                "L1": _reading("1", "W", 31),
                "L2": _reading("2", "W"),
                "L3": _reading("3", "W"),
            },
            now=NOW,
        )


def test_phase_observation_rejects_pair_skew_over_ten_seconds() -> None:
    """Individually fresh sensor states still need close timestamp alignment."""
    p1 = normalize_homewizard_phases(
        {
            "L1": _reading("100", "W", 0),
            "L2": _reading("200", "W", 0),
            "L3": _reading("300", "W", 0),
        },
        now=NOW,
    )
    battery_power = normalize_power_reading(
        _reading("100", "W", 11), now=NOW, label="Battery power"
    )

    with pytest.raises(PriceDataError, match="paired"):
        make_phase_observation(battery_power, p1)


def test_battery_telemetry_preserves_unavailable_reserve_and_checks_limits() -> None:
    """No reserve is inferred, and every required telemetry value is validated."""
    telemetry = normalize_battery_telemetry(
        soc=_reading("55", "%"),
        ac_power=_reading("-300", "W"),
        charge_limit=_reading("1.2", "kW"),
        discharge_limit=_reading("2.5", "kW"),
        minimum_soc_reserve=None,
        now=NOW,
    )

    assert telemetry.soc_percent == 55
    assert telemetry.ac_power_w == -300
    assert telemetry.charge_limit_w == 1200
    assert telemetry.discharge_limit_w == 2500
    assert telemetry.minimum_soc_reserve_percent is None

    with pytest.raises(PriceDataError, match="non-negative"):
        normalize_battery_telemetry(
            soc=_reading("55", "%"),
            ac_power=_reading("300", "W"),
            charge_limit=_reading("-10", "W"),
            discharge_limit=_reading("2500", "W"),
            minimum_soc_reserve=_reading("10", "%"),
            now=NOW,
        )
