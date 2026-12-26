"""Regression tests for the installed HME-03 runtime sensor integration."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.wattomaton import DOMAIN
from custom_components.wattomaton.load import LoadHistoryInterval


def _entry_data() -> dict:
    """Return a complete configuration using the test state's entity IDs."""
    return {
        "name": "Runtime home",
        "nordpool_entry_id": "np-1",
        "nordpool_area": "NL",
        "currency": "EUR",
        "household_load_entity": "sensor.whole_home_power",
        "battery_ac_power_entity": "sensor.test_battery_power",
        "phase_l1_entity": "sensor.test_p1_l1_power",
        "phase_l2_entity": "sensor.test_p1_l2_power",
        "phase_l3_entity": "sensor.test_p1_l3_power",
        "import_energy_tax": 0,
        "import_vat_percent": 0,
        "import_handling_fee": 0,
        "export_energy_tax": 0,
        "export_vat_percent": 0,
        "export_handling_fee": 0,
        "import_l1_cap_w": 2500,
        "import_l2_cap_w": 2400,
        "import_l3_cap_w": 2300,
        "export_l1_cap_w": 800,
        "export_l2_cap_w": 700,
        "export_l3_cap_w": 600,
        "pv_entity": "sensor.pv_forecast",
    }


def _set_power(hass, entity_id: str, value: int) -> None:
    """Publish a local W reading with metadata expected from power sensors."""
    hass.states.async_set(
        entity_id,
        str(value),
        {"unit_of_measurement": "W", "device_class": "power", "state_class": "measurement"},
    )


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_runtime_exposes_live_power_history_forecast_and_passive_phase(
    hass, monkeypatch
) -> None:
    """Live entities and the history forecast appear without battery commands."""
    from custom_components.wattomaton import coordinator as coordinator_module

    async def fake_history(_hass, *, entity_id, horizon_start, timezone_name):
        """Return four weeks of complete UTC quarter-hour household energy."""
        history_start = horizon_start.replace(hour=0, minute=0, second=0, microsecond=0)
        history_start -= timedelta(days=28)
        return [
            LoadHistoryInterval(
                timestamp=history_start + timedelta(minutes=15 * slot),
                duration=timedelta(minutes=15),
                value=0.075,
                unit="kWh",
            )
            for slot in range(28 * 96)
        ]

    monkeypatch.setattr(coordinator_module, "async_fetch_recorder_load_history", fake_history)
    _set_power(hass, "sensor.test_battery_power", 0)
    _set_power(hass, "sensor.test_p1_l1_power", 1000)
    _set_power(hass, "sensor.test_p1_l2_power", 1000)
    _set_power(hass, "sensor.test_p1_l3_power", 1000)
    hass.states.async_set(
        "sensor.whole_home_power",
        "500",
        {"unit_of_measurement": "W", "device_class": "power", "state_class": "measurement"},
    )

    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], _entry_data())
    assert result["type"] == "create_entry"

    assert hass.states.get("sensor.runtime_home_battery_ac_power").state == "0.0"
    assert hass.states.get("sensor.runtime_home_grid_power_l1").state == "1000.0"
    assert hass.states.get("sensor.runtime_home_detected_battery_phase").state == "unknown"
    forecast = hass.states.get("sensor.runtime_home_household_load_forecast")
    assert float(forecast.state) == pytest.approx(0.075)
    assert forecast.attributes["source_resolution"] == "quarter-hour"
    assert hass.states.get("sensor.runtime_home_input_status").state == "monitoring_inputs"
    assert hass.states.get("sensor.runtime_home_input_status").attributes[
        "market_prices"
    ] == "not_refreshed_in_this_stage"

    coordinator = hass.data[DOMAIN][hass.config_entries.async_entries(DOMAIN)[0].entry_id]
    battery_values = [300, -300, 300, -300, 300]
    l2_values = [700, 1300, 700, 1300, 700]
    for battery_w, l2_w in zip(battery_values, l2_values):
        _set_power(hass, "sensor.test_battery_power", battery_w)
        _set_power(hass, "sensor.test_p1_l2_power", l2_w)
        await coordinator.async_refresh()

    assert hass.states.get("sensor.runtime_home_detected_battery_phase").state == "L2"
    assert hass.states.get("sensor.runtime_home_detected_battery_phase").attributes[
        "import_caps_w"
    ]["L2"] == 2400


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_runtime_reports_waiting_when_selected_sources_are_missing(hass) -> None:
    """Unavailable telemetry/history stays visible instead of becoming zero."""
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    await hass.config_entries.flow.async_configure(flow["flow_id"], _entry_data())

    phase = hass.states.get("sensor.runtime_home_detected_battery_phase")
    status = hass.states.get("sensor.runtime_home_input_status")
    assert phase.state == "unknown"
    assert status.state == "waiting_for_data"
    assert status.attributes["telemetry_error"]
    assert status.attributes["load_error"]
