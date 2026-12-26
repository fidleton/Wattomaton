"""Regression coverage for the development-only Home Assistant simulator."""

from pathlib import Path

import custom_components
import pytest

custom_components.__path__.append(
    str(Path(__file__).parents[1] / "dev_custom_components")
)

from dev_custom_components.wattomaton_dev_simulator import SimulatorCoordinator
from dev_custom_components.wattomaton_dev_simulator.number import (
    CONTROLS,
    SimulatedPowerControl,
)
from dev_custom_components.wattomaton_dev_simulator.sensor import (
    READINGS,
    SimulatedPowerSensor,
)
from dev_custom_components.wattomaton_dev_simulator import DOMAIN as SIMULATOR_DOMAIN


def _wattomaton_setup():
    """Use explicit zero tariff values while leaving simulated devices local."""
    return {
        "name": "Test",
        "nordpool_entry_id": "np-1",
        "nordpool_area": "NL",
        "currency": "EUR",
        "household_load_entity": "sensor.whole_home_energy",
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
        "import_l2_cap_w": 2500,
        "import_l3_cap_w": 2500,
        "export_l1_cap_w": 800,
        "export_l2_cap_w": 800,
        "export_l3_cap_w": 800,
        "pv_entity": "sensor.test_pv_forecast",
    }


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_dev_control_updates_sensor_without_hardware(hass):
    """Number controls update only the local test coordinator and sensor view."""
    flow = await hass.config_entries.flow.async_init(
        "wattomaton", context={"source": "user"}
    )
    await hass.config_entries.flow.async_configure(
        flow["flow_id"], _wattomaton_setup()
    )
    wattomaton_entry = hass.config_entries.async_entries("wattomaton")[0]

    coordinator = SimulatorCoordinator(hass, wattomaton_entry)
    sensor = SimulatedPowerSensor(coordinator, READINGS[0])
    control = SimulatedPowerControl(coordinator, CONTROLS[0])

    assert sensor.native_value == 0
    await control.async_set_native_value(-425)
    assert sensor.native_value == -425
    assert control.native_value == -425

    with pytest.raises(ValueError, match="between -5000 W and 5000 W"):
        coordinator.set_reading("l1_power_w", 5001)


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_dev_simulator_config_entry_creates_and_unloads_entities(hass):
    """The separately mounted simulator exposes sensors and UI number controls."""
    result = await hass.config_entries.flow.async_init(
        SIMULATOR_DOMAIN, context={"source": "user"}
    )
    assert result["type"] == "create_entry"

    entry = hass.config_entries.async_entries(SIMULATOR_DOMAIN)[0]
    assert hass.states.get("sensor.wattomaton_test_home_test_battery_power").state == "0"
    assert hass.states.get("sensor.wattomaton_test_home_test_p1_l1_power").state == "0"
    assert (
        hass.states.get("number.wattomaton_test_home_set_test_battery_power").state
        == "0"
    )

    await hass.services.async_call(
        "number",
        "set_value",
        {
            "entity_id": "number.wattomaton_test_home_set_test_battery_power",
            "value": -425,
        },
        blocking=True,
    )
    assert hass.states.get("sensor.wattomaton_test_home_test_battery_power").state == "-425"

    assert await hass.config_entries.async_unload(entry.entry_id)
    # Home Assistant keeps the registry entry for restore and marks it unavailable.
    assert (
        hass.states.get("sensor.wattomaton_test_home_test_battery_power").state
        == "unavailable"
    )
    assert entry.entry_id not in hass.data[SIMULATOR_DOMAIN]
