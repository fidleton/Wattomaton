"""Regression coverage for HME-02 integration discovery and lifecycle."""

import pytest

from custom_components.wattomaton import DOMAIN
from custom_components.wattomaton.coordinator import WattomatonCoordinator
from tests.hme02_simulator import SimulatedBatteryAndP1


def _setup_input(name="Test home"):
    """Provide valid read-only sources for the expanded HME-03 setup form."""
    return {
        "name": name,
        "nordpool_entry_id": "np-1",
        "nordpool_area": "NL",
        "currency": "EUR",
        "household_load_entity": "sensor.whole_home_energy",
        "battery_ac_power_entity": "sensor.battery_ac_power",
        "phase_l1_entity": "sensor.p1_l1_power",
        "phase_l2_entity": "sensor.p1_l2_power",
        "phase_l3_entity": "sensor.p1_l3_power",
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
        "pv_entity": "sensor.pv_forecast",
    }


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_config_flow_sets_up_and_unloads_entry(hass):
    """A UI-created entry gets isolated runtime storage that unload removes."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _setup_input()
    )
    assert result["type"] == "create_entry"
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.title == "Test home"

    # Config-flow-created entries are set up automatically by Home Assistant.
    runtime = hass.data[DOMAIN][entry.entry_id]
    assert isinstance(runtime, WattomatonCoordinator)
    assert runtime.configuration.nordpool_area == "NL"
    assert hass.states.get("sensor.test_home_detected_battery_phase").state == "unknown"
    assert hass.states.get("sensor.test_home_input_status").state == "waiting_for_data"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.entry_id not in hass.data[DOMAIN]

    # A restart or re-enable must be able to recreate the entry runtime.
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert isinstance(hass.data[DOMAIN][entry.entry_id], WattomatonCoordinator)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.entry_id not in hass.data[DOMAIN]


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_config_flow_rejects_duplicate_entries(hass):
    """Only one Wattomaton runtime is allowed for this MVP slice."""
    first = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    await hass.config_entries.flow.async_configure(
        first["flow_id"], _setup_input()
    )

    duplicate = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert duplicate["type"] == "abort"
    assert duplicate["reason"] == "already_configured"


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_test_only_battery_and_phase_fixture_is_controllable(hass):
    """Tests can vary battery and per-phase readings without hardware access."""
    simulator = SimulatedBatteryAndP1(hass)
    await simulator.async_set(
        battery_power_w=450,
        l1_power_w=120,
        l2_power_w=800,
        l3_power_w=-25,
    )

    assert hass.states.get("sensor.test_battery_power").state == "450"
    assert hass.states.get("sensor.test_p1_l1_power").state == "120"
    assert hass.states.get("sensor.test_p1_l2_power").state == "800"
    assert hass.states.get("sensor.test_p1_l3_power").state == "-25"

    await simulator.async_set(battery_power_w=-300, l2_power_w=1100)
    assert hass.states.get("sensor.test_battery_power").state == "-300"
    assert hass.states.get("sensor.test_p1_l2_power").state == "1100"
