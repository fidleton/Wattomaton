"""Tests for validating battery settings in the post-setup add-battery flow."""

import pytest

from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.wattomaton.const import DOMAIN

INITIAL_CONFIGURATION = {
    "price_source": "zonneplan",
    "homewizard_ip_address": "192.0.2.10",
    "pv_forecast_source": "open_meteo",
}

VALID_BATTERY_SETTINGS = {
    "capacity_kwh": 0.1,
    "min_soc_percent": 0,
    "max_soc_percent": 100,
    "max_charge_power_kw": 0.1,
    "max_discharge_power_kw": 0.1,
    "charge_efficiency": 1,
    "discharge_efficiency": 1,
}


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

    with pytest.raises(InvalidData) as error:
        await hass.config_entries.options.async_configure(
            flow["flow_id"],
            user_input={**VALID_BATTERY_SETTINGS, setting: invalid_value},
        )

    assert error.value.path == [setting]
    assert setting in error.value.schema_errors


@pytest.mark.parametrize(
    ("min_soc", "max_soc"),
    [
        (50, 50),
        (51, 50),
    ],
)
async def test_add_battery_flow_rejects_invalid_soc_order(hass, min_soc, max_soc):
    """Require the minimum SoC to be strictly lower than the maximum SoC."""
    flow = await _start_battery_options_flow(hass)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            flow["flow_id"],
            user_input={
                **VALID_BATTERY_SETTINGS,
                "min_soc_percent": min_soc,
                "max_soc_percent": max_soc,
            },
        )


async def test_add_battery_flow_accepts_contract_boundaries(hass):
    """Accept positive limits, SoC endpoints, and 100% efficiency."""
    flow = await _start_battery_options_flow(hass)

    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        user_input=VALID_BATTERY_SETTINGS,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == VALID_BATTERY_SETTINGS
