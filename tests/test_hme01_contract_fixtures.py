"""Guard the HME-01 examples against drifting from their frozen contracts."""

import json
from pathlib import Path


FIXTURES = Path(__file__).parent / "fixtures" / "hme01"


def load_fixture(name: str) -> dict:
    """Load a named HME-01 JSON example from the checked-in fixture set."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_price_fixtures_preserve_units_gaps_and_hour_expansion() -> None:
    """Nord Pool examples retain currency/MWh conversion and reject gaps."""
    quarter_hour = load_fixture("nordpool_quarter_hourly.json")
    hourly = load_fixture("nordpool_hourly_resolution.json")

    assert quarter_hour["price_unit"] == "EUR/MWh"
    assert quarter_hour["response"]["NL"][1]["price"] / 1000 == -0.04
    assert "intentionally missing" in quarter_hour["notes"][0]
    assert hourly["response"]["NL"][0]["price"] / 1000 == 0.3205
    assert len(hourly["expected_quarter_hour_slots"]) == 4


def test_phase_fixture_covers_both_directions_staleness_and_replug() -> None:
    """Phase evidence includes charge/discharge, stale input, and phase change."""
    fixture = load_fixture("homewizard_phase_observations.json")
    events = fixture["detected_l2_events"]
    battery_values = [event["battery_w"] for event in events]

    assert fixture["battery_power_sign"] == "positive_discharge_negative_charge"
    assert fixture["p1_power_sign"] == "positive_import_negative_export"
    assert any(value > 0 for value in battery_values)
    assert any(value < 0 for value in battery_values)
    assert fixture["stale_event"]["expected_result"] == "phase_input_stale"
    assert fixture["phase_change"]["expected_result"].startswith("invalidate_L2")


def test_read_only_zendure_soc_observation_uses_tenths_of_percent() -> None:
    """The sanitized hardware sample preserves the documented SOC scale."""
    fixture = load_fixture("zendure_soc_scale_observed.json")

    assert fixture["fixture_kind"] == "sanitized_read_only_hardware_observation"
    assert fixture["raw_properties"]["minSoc"] / 10 == fixture["normalized"][
        "minimum_soc_percent"
    ]
    assert fixture["raw_properties"]["socSet"] / 10 == fixture["normalized"][
        "soc_target_percent"
    ]
    assert "No device properties were written." in fixture["notes"]


def test_forecast_and_interval_fixtures_keep_dst_and_unknown_phase_rules() -> None:
    """Weather, load, and battery examples retain interval/control meanings."""
    weather = load_fixture("open_meteo_radiation.json")
    interval = load_fixture("recorder_and_interval.json")

    assert weather["display_timezone"] == "Europe/Amsterdam"
    assert "2026-03-29T01:00Z displays as 03:00" in weather["notes"][-1]
    assert interval["interval_record"]["duration_seconds"] == 900
    assert interval["battery_targets"]["idle_w"] == 0
    assert interval["battery_targets"]["unknown_phase_discharge_max_w"] == 800
    assert (
        interval["battery_targets"]["unknown_phase_charge_limit"]
        == "normal_adapter_and_user_limits"
    )
