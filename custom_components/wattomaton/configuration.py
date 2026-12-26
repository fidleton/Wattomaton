"""Validate the source and tariff settings collected by the HME-03 config flow.

This module stores only Home Assistant entity/config-entry references and
numeric assumptions. It deliberately contains no battery command interface.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from .prices import DirectionalTariff, PriceDataError, TariffAdjustments
from .pv import PVSystem
from .phase import PHASES, Phase


@dataclass(frozen=True)
class InputConfiguration:
    """Validated entity references, tariff adjustments, and phase caps."""

    nordpool_entry_id: str
    nordpool_area: str
    currency: str
    household_load_entity: str
    battery_ac_power_entity: str
    phase_entities: dict[Phase, str]
    tariffs: TariffAdjustments
    import_caps_w: dict[str, float]
    export_caps_w: dict[str, float]
    pv_entity: str | None
    pv_latitude: float | None
    pv_longitude: float | None
    pv_system: PVSystem | None


def validate_input_configuration(data: dict[str, Any]) -> InputConfiguration:
    """Reject missing references, invalid tariff values, and partial PV setup.

    Entity IDs and a Nord Pool config-entry ID must be explicit so a missing
    source cannot silently become a zero-valued input. PV is either provided
    by a selected HA entity or fully described by the Open-Meteo system fields.
    """
    required_strings = (
        "nordpool_entry_id",
        "nordpool_area",
        "currency",
        "household_load_entity",
        "battery_ac_power_entity",
        *(f"phase_{phase.lower()}_entity" for phase in PHASES),
    )
    for key in required_strings:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise PriceDataError(f"{key.replace('_', ' ')} is required")

    currency = data["currency"].strip().upper()
    area = data["nordpool_area"].strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise PriceDataError("Currency must be a three-letter ISO 4217 code")
    if not area.isalnum():
        raise PriceDataError("Nord Pool area must be a non-empty area code")

    try:
        tariffs = TariffAdjustments(
            import_tariff=DirectionalTariff(
                data["import_energy_tax"],
                data["import_vat_percent"],
                data["import_handling_fee"],
            ),
            export_tariff=DirectionalTariff(
                data["export_energy_tax"],
                data["export_vat_percent"],
                data["export_handling_fee"],
            ),
        )
    except (KeyError, TypeError) as err:
        raise PriceDataError("All six import/export tariff values are required") from err

    import_caps = _caps(data, "import")
    export_caps = _caps(data, "export")
    pv_entity = _optional_text(data.get("pv_entity"))
    pv_system: PVSystem | None = None
    pv_keys = (
        "pv_latitude",
        "pv_longitude",
        "pv_capacity_kwp",
        "pv_tilt_degrees",
        "pv_azimuth_degrees",
        "pv_losses_percent",
    )
    if pv_entity is None:
        latitude, longitude, capacity, tilt, azimuth, losses = (
            _required_number(data.get(key), key) for key in pv_keys
        )
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise PriceDataError("Open-Meteo PV latitude/longitude are out of range")
        try:
            pv_system = PVSystem(capacity, tilt, azimuth, losses)
        except (TypeError, ValueError) as err:
            raise PriceDataError(f"Open-Meteo PV configuration is invalid: {err}") from err

    return InputConfiguration(
        nordpool_entry_id=data["nordpool_entry_id"].strip(),
        nordpool_area=area,
        currency=currency,
        household_load_entity=data["household_load_entity"].strip(),
        battery_ac_power_entity=data["battery_ac_power_entity"].strip(),
        phase_entities={
            phase: data[f"phase_{phase.lower()}_entity"].strip() for phase in PHASES
        },
        tariffs=tariffs,
        import_caps_w=import_caps,
        export_caps_w=export_caps,
        pv_entity=pv_entity,
        pv_latitude=(float(data["pv_latitude"]) if pv_system is not None else None),
        pv_longitude=(float(data["pv_longitude"]) if pv_system is not None else None),
        pv_system=pv_system,
    )


def _caps(data: dict[str, Any], direction: str) -> dict[str, float]:
    """Require finite non-negative watt caps independently for all phases."""
    result: dict[str, float] = {}
    for phase in PHASES:
        key = f"{direction}_{phase.lower()}_cap_w"
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PriceDataError(f"{direction.title()} cap for {phase} must be in watts")
        if not math.isfinite(value) or value < 0:
            raise PriceDataError(
                f"{direction.title()} cap for {phase} must be finite and non-negative"
            )
        result[phase] = float(value)
    return result


def _optional_text(value: Any) -> str | None:
    """Normalize a blank optional entity field to no selected entity."""
    return value.strip() or None if isinstance(value, str) else None


def _finite_number(value: Any) -> bool:
    """Accept real finite numeric values and reject booleans explicitly."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _required_number(value: Any, label: str) -> float:
    """Return a configured finite value or explain which assumption is absent."""
    if not _finite_number(value):
        raise PriceDataError(
            "Select a PV forecast entity or provide all finite Open-Meteo values; "
            f"{label.replace('_', ' ')} is missing or invalid"
        )
    return float(value)
