"""Regression tests for the HME-03 input configuration contract."""

import pytest

from custom_components.wattomaton.configuration import validate_input_configuration
from custom_components.wattomaton.prices import PriceDataError
from custom_components.wattomaton import DOMAIN


def _configuration() -> dict:
    """Return a complete configuration with distinct tariffs and phase caps."""
    return {
        "nordpool_entry_id": "nordpool-entry",
        "nordpool_area": "nl",
        "currency": "eur",
        "household_load_entity": "sensor.whole_home_energy",
        "battery_ac_power_entity": "sensor.battery_ac_power",
        "phase_l1_entity": "sensor.p1_l1_power",
        "phase_l2_entity": "sensor.p1_l2_power",
        "phase_l3_entity": "sensor.p1_l3_power",
        "import_energy_tax": 0.1,
        "import_vat_percent": 21,
        "import_handling_fee": 0.02,
        "export_energy_tax": 0,
        "export_vat_percent": 0,
        "export_handling_fee": -0.01,
        "import_l1_cap_w": 2500,
        "import_l2_cap_w": 0,
        "import_l3_cap_w": 1800,
        "export_l1_cap_w": 800,
        "export_l2_cap_w": 900,
        "export_l3_cap_w": 700,
        "pv_entity": "",
        "pv_latitude": 52.1,
        "pv_longitude": 5.1,
        "pv_capacity_kwp": 5.2,
        "pv_tilt_degrees": 35,
        "pv_azimuth_degrees": 0,
        "pv_losses_percent": 12,
    }


def test_normalizes_explicit_tariffs_phase_caps_and_open_meteo_setup() -> None:
    """All directional and phase-specific settings survive normalization."""
    config = validate_input_configuration(_configuration())

    assert config.nordpool_area == "NL"
    assert config.currency == "EUR"
    assert config.tariffs.import_tariff.energy_tax_per_kwh == 0.1
    assert config.tariffs.export_tariff.handling_fee_per_kwh == -0.01
    assert config.import_caps_w == {"L1": 2500, "L2": 0, "L3": 1800}
    assert config.export_caps_w == {"L1": 800, "L2": 900, "L3": 700}
    assert config.pv_system is not None
    assert config.pv_system.capacity_kwp == 5.2
    assert config.pv_latitude == 52.1
    assert config.pv_longitude == 5.1


def test_ha_pv_entity_does_not_require_open_meteo_assumptions() -> None:
    """A selected HA forecast is sufficient without PV system parameters."""
    data = _configuration()
    data["pv_entity"] = "sensor.pv_forecast"
    for key in (
        "pv_capacity_kwp",
        "pv_latitude",
        "pv_longitude",
        "pv_tilt_degrees",
        "pv_azimuth_degrees",
        "pv_losses_percent",
    ):
        data.pop(key)

    config = validate_input_configuration(data)

    assert config.pv_entity == "sensor.pv_forecast"
    assert config.pv_system is None


def test_requires_complete_pv_setup_when_no_entity_is_selected() -> None:
    """Partial Open-Meteo assumptions remain a visible configuration error."""
    data = _configuration()
    data.pop("pv_losses_percent")

    with pytest.raises(PriceDataError, match="all finite Open-Meteo values"):
        validate_input_configuration(data)


@pytest.mark.parametrize(
    "key, value, message",
    [
        ("import_l2_cap_w", -1, "non-negative"),
        ("export_l1_cap_w", float("inf"), "finite"),
        ("import_vat_percent", 101, "VAT"),
        ("currency", "EURO", "ISO 4217"),
        ("phase_l3_entity", " ", "phase l3 entity is required"),
    ],
)
def test_rejects_bad_caps_tariffs_and_missing_sources(
    key: str, value: object, message: str
) -> None:
    """Bad units/settings and absent references cannot enter config data."""
    data = _configuration()
    data[key] = value

    with pytest.raises(PriceDataError, match=message):
        validate_input_configuration(data)


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_config_flow_saves_validated_inputs_and_canonical_currency(hass) -> None:
    """The UI setup persists normalized values and explicit source references."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Configured home", **_configuration()}
    )

    assert result["type"] == "create_entry"
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.data["currency"] == "EUR"
    assert entry.data["import_l2_cap_w"] == 0
    assert entry.data["phase_l2_entity"] == "sensor.p1_l2_power"


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_config_flow_shows_form_error_for_partial_pv_setup(hass) -> None:
    """Invalid setup remains on the form with an actionable error key."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    data = _configuration()
    data.pop("pv_losses_percent")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_configuration"}
