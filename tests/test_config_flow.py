"""Tests for required Wattomaton input-source selections."""

import pytest

from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.wattomaton.const import DOMAIN

SOURCE_SELECTIONS = {
    "price_source": "zonneplan",
    "homewizard_ip_address": "192.0.2.10",
    "pv_forecast_source": "open_meteo",
    "max_grid_power_kw": 5.0,
}


async def test_user_flow_accepts_selected_sources(hass):
    """The flow stores its selected providers and one shared grid power limit."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input=SOURCE_SELECTIONS,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    expected_entry_data = {
        **SOURCE_SELECTIONS,
        "import_price_field": "price_tax_included",
        "export_compensation_source": "price_tax_excluded",
        "time_zone": hass.config.time_zone,
    }

    assert result["data"] == expected_entry_data
    config_entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert config_entry.data == expected_entry_data


async def test_user_flow_retains_price_semantics_and_local_timezone(hass):
    """The saved entry preserves tariff meaning and Home Assistant's local zone."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input=SOURCE_SELECTIONS,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    config_entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert config_entry.data["import_price_field"] == "price_tax_included"
    assert config_entry.data["export_compensation_source"] == "price_tax_excluded"
    assert config_entry.data["time_zone"] == "Europe/Amsterdam"


async def test_user_flow_offers_one_shared_grid_power_setting(hass):
    """The form exposes one grid limit without import/export-specific toggles."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )

    field_names = {key.schema for key in result["data_schema"].schema}
    assert field_names == set(SOURCE_SELECTIONS)


async def test_user_flow_rejects_zero_grid_power(hass):
    """A zero shared import/export power limit is not a valid maximum."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={**SOURCE_SELECTIONS, "max_grid_power_kw": 0},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"max_grid_power_kw": "invalid_grid_power"}
    assert hass.config_entries.async_entries(DOMAIN) == []


@pytest.mark.parametrize("invalid_value", [-0.1, "not-a-number"])
async def test_user_flow_rejects_invalid_grid_power_values(hass, invalid_value):
    """The grid power limit must be numeric and cannot be negative."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )

    with pytest.raises(InvalidData) as error:
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={**SOURCE_SELECTIONS, "max_grid_power_kw": invalid_value},
        )

    assert error.value.path == ["max_grid_power_kw"]
    assert "max_grid_power_kw" in error.value.schema_errors


@pytest.mark.parametrize(
    ("source_key", "invalid_value"),
    [
        ("price_source", "unsupported"),
        ("pv_forecast_source", "unsupported"),
    ],
)
async def test_user_flow_rejects_unavailable_providers(hass, source_key, invalid_value):
    """Source selectors restrict provider choices to the implemented sources."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )

    with pytest.raises(InvalidData) as error:
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={**SOURCE_SELECTIONS, source_key: invalid_value},
        )

    assert error.value.path == [source_key]
    assert source_key in error.value.schema_errors


@pytest.mark.parametrize("missing_source", SOURCE_SELECTIONS)
async def test_user_flow_rejects_each_missing_source(hass, missing_source):
    """Every selected source is required before the integration can be configured."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )
    incomplete_selection = {
        key: value for key, value in SOURCE_SELECTIONS.items() if key != missing_source
    }

    with pytest.raises(InvalidData) as error:
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input=incomplete_selection,
        )

    assert error.value.path == [missing_source]
    assert missing_source in error.value.schema_errors
    assert hass.config_entries.async_entries(DOMAIN) == []
