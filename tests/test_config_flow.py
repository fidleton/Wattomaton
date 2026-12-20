"""Tests for required Wattomaton input-source selections."""

import pytest

from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.wattomaton.const import DOMAIN

SOURCE_SELECTIONS = {
    "price_source": "zonneplan",
    "homewizard_ip_address": "192.0.2.10",
    "pv_forecast_source": "open_meteo",
}


async def test_user_flow_accepts_selected_sources(hass):
    """The flow accepts the Zonneplan API, HomeWizard local API, and Open-Meteo."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input=SOURCE_SELECTIONS,
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == SOURCE_SELECTIONS
    config_entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert config_entry.data == SOURCE_SELECTIONS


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
