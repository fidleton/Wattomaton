"""Tests for validating battery settings in the post-setup add-battery flow."""

import pytest

from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import device_registry as dr

from custom_components.wattomaton.adapters.zendure import (
    ZendureSolarFlow3000MixAdapter,
)
from custom_components.wattomaton.adapters.zendure import ZendureBatteryDiscovery
from custom_components.wattomaton.const import DOMAIN

INITIAL_CONFIGURATION = {
    "price_source": "zonneplan",
    "homewizard_ip_address": "192.0.2.10",
    "pv_forecast_source": "open_meteo",
    "max_grid_power_kw": 5.0,
}

VALID_BATTERY_SETTINGS = {
    "provider": "zendure",
    "model": "solarflow_3000_mix_ac_plus",
    "host": "192.0.2.10",
    "port": 80,
    "capacity_kwh": 0.1,
    "min_soc_percent": 0,
    "max_soc_percent": 100,
    "max_charge_power_kw": 0.1,
    "max_discharge_power_kw": 0.1,
    "charge_efficiency": 1,
    "discharge_efficiency": 1,
}


@pytest.fixture(autouse=True)
def mock_zendure_discovery(monkeypatch):
    """Keep flow tests local while providing realistic reported power limits."""
    async def async_discover(self):
        return ZendureBatteryDiscovery(
            serial_number="WATTOMATON-TEST-1",
            product_name="solarFlow3000MixAC+",
            software_version="test-firmware",
            max_charge_power_kw=3,
            max_discharge_power_kw=3,
        )

    monkeypatch.setattr(
        ZendureSolarFlow3000MixAdapter,
        "async_discover",
        async_discover,
    )


async def _start_battery_options_flow(hass):
    """Create an integration entry, then start its post-setup options flow."""
    config_flow = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )
    created_entry = await hass.config_entries.flow.async_configure(
        config_flow["flow_id"],
        user_input=INITIAL_CONFIGURATION,
    )

    assert created_entry["type"] is FlowResultType.CREATE_ENTRY
    config_entry = hass.config_entries.async_entries(DOMAIN)[0]
    return await hass.config_entries.options.async_init(config_entry.entry_id)


@pytest.mark.parametrize(
    ("setting", "invalid_value"),
    [
        ("capacity_kwh", 0),
        ("capacity_kwh", -0.1),
        ("max_charge_power_kw", 0),
        ("max_charge_power_kw", -0.1),
        ("max_discharge_power_kw", 0),
        ("max_discharge_power_kw", -0.1),
        ("min_soc_percent", -1),
        ("min_soc_percent", 101),
        ("max_soc_percent", -1),
        ("max_soc_percent", 101),
        ("charge_efficiency", 0),
        ("charge_efficiency", -0.1),
        ("charge_efficiency", 1.01),
        ("discharge_efficiency", 0),
        ("discharge_efficiency", -0.1),
        ("discharge_efficiency", 1.01),
        ("capacity_kwh", "not-a-number"),
        ("min_soc_percent", "not-a-number"),
        ("max_soc_percent", "not-a-number"),
        ("max_charge_power_kw", "not-a-number"),
        ("max_discharge_power_kw", "not-a-number"),
        ("charge_efficiency", "not-a-number"),
        ("discharge_efficiency", "not-a-number"),
    ],
)
async def test_add_battery_flow_rejects_invalid_setting_values(
    hass, setting, invalid_value
):
    """Reject non-positive, out-of-range, and non-numeric battery settings."""
    flow = await _start_battery_options_flow(hass)

    if isinstance(invalid_value, str):
        with pytest.raises(InvalidData) as error:
            await hass.config_entries.options.async_configure(
                flow["flow_id"],
                user_input={**VALID_BATTERY_SETTINGS, setting: invalid_value},
            )

        assert error.value.path == [setting]
        assert setting in error.value.schema_errors
        return

    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        user_input={**VALID_BATTERY_SETTINGS, setting: invalid_value},
    )

    assert result["type"] is FlowResultType.FORM
    expected_error = (
        "invalid_capacity"
        if setting == "capacity_kwh"
        else "invalid_efficiency"
        if "efficiency" in setting
        else "invalid_soc"
        if "soc_percent" in setting
        else "invalid_power"
    )
    assert result["errors"][setting] == expected_error


@pytest.mark.parametrize(
    ("min_soc", "max_soc"),
    [
        (50, 50),
        (51, 70),
        (10, 69),
    ],
)
async def test_add_battery_flow_rejects_invalid_soc_ranges(hass, min_soc, max_soc):
    """Reject invalid shared SoC ordering and Zendure's model-specific bounds."""
    flow = await _start_battery_options_flow(hass)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        user_input={
            **VALID_BATTERY_SETTINGS,
            "min_soc_percent": min_soc,
            "max_soc_percent": max_soc,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"]


async def test_add_battery_flow_rejects_power_above_discovered_hardware_limit(hass):
    """The provider's reported capability bounds the saved charge setting."""
    flow = await _start_battery_options_flow(hass)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        user_input={**VALID_BATTERY_SETTINGS, "max_charge_power_kw": 3.1},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"max_charge_power_kw": "exceeds_hardware_limit"}


async def test_add_battery_flow_saves_and_loads_battery_device(hass):
    """Persist the discovered identity and settings, then register its device."""
    config_flow = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )
    created_entry = await hass.config_entries.flow.async_configure(
        config_flow["flow_id"],
        user_input=INITIAL_CONFIGURATION,
    )
    config_entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert created_entry["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.data["max_grid_power_kw"] == 5.0

    flow = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        user_input=VALID_BATTERY_SETTINGS,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    saved_battery = result["data"]["batteries"][0]
    assert saved_battery["provider"] == "zendure"
    assert saved_battery["provider_configuration"]["model"] == "solarflow_3000_mix_ac_plus"
    assert saved_battery["capacity_kwh"] == 0.1
    assert saved_battery["max_charge_power_kw"] == 0.1
    assert saved_battery["charge_efficiency"] == 1
    assert config_entry.options == result["data"]

    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, saved_battery["battery_id"]),
        config_entry.entry_id,
    )
    assert device is not None
    assert device.serial_number == "WATTOMATON-TEST-1"
    assert saved_battery["battery_id"] in hass.data[DOMAIN][config_entry.entry_id]


async def test_add_battery_flow_does_not_save_unreachable_device(hass, monkeypatch):
    """Surface API connection errors and leave the options empty."""
    async def cannot_discover(self):
        from custom_components.wattomaton.adapters.zendure import BatteryConnectionError

        raise BatteryConnectionError

    monkeypatch.setattr(ZendureSolarFlow3000MixAdapter, "async_discover", cannot_discover)
    flow = await _start_battery_options_flow(hass)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        user_input=VALID_BATTERY_SETTINGS,
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert hass.config_entries.async_entries(DOMAIN)[0].options == {}


async def test_add_battery_flow_accepts_contract_boundaries(hass):
    """Accept the supported Zendure SoC endpoints and 100% efficiency."""
    flow = await _start_battery_options_flow(hass)

    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        user_input={
            **VALID_BATTERY_SETTINGS,
            "min_soc_percent": 0,
            "max_soc_percent": 100,
            "charge_efficiency": 1,
            "discharge_efficiency": 1,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
