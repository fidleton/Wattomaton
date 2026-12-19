"""Tests for required Wattomaton input-source selections."""

import pytest

from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.wattomaton.const import DOMAIN

SOURCE_SELECTIONS = {
    "price_entity_id": "sensor.zonneplan_next_hour_electricity_price",
    "homewizard_ip_address": "192.0.2.10",
    "pv_forecast_source": "open_meteo",
}


async def test_user_flow_accepts_selected_sources(hass):
    """The flow accepts Zonneplan, HomeWizard local API, and Open-Meteo sources."""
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
