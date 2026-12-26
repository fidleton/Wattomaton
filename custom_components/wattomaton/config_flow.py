"""Config flow for creating the single Wattomaton integration entry."""

import probatio
from typing import Any

from homeassistant import config_entries

from . import DOMAIN
from .configuration import validate_input_configuration
from .prices import PriceDataError


class WattomatonConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Collect explicit input sources and tariff assumptions for HME-03."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Create one named entry; the singleton check prevents duplicate runtimes."""
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")

        if user_input is not None:
            name = user_input["name"].strip() or "Wattomaton"
            try:
                configuration = validate_input_configuration(user_input)
            except PriceDataError:
                return self.async_show_form(
                    step_id="user",
                    data_schema=_schema(),
                    errors={"base": "invalid_configuration"},
                )
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=name,
                data={"name": name, **user_input, "currency": configuration.currency},
            )

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(),
        )


def _schema():
    """Build a single setup form with explicit zero-capable numeric values."""
    fields: dict[Any, Any] = {
        probatio.Optional("name", default="Wattomaton"): str,
        probatio.Required("nordpool_entry_id"): str,
        probatio.Required("nordpool_area"): str,
        probatio.Required("currency"): str,
        probatio.Required("household_load_entity"): str,
        probatio.Required("battery_ac_power_entity"): str,
    }
    for phase in ("l1", "l2", "l3"):
        fields[probatio.Required(f"phase_{phase}_entity")] = str
    for direction in ("import", "export"):
        fields[probatio.Required(f"{direction}_energy_tax")] = float
        fields[probatio.Required(f"{direction}_vat_percent")] = float
        fields[probatio.Required(f"{direction}_handling_fee")] = float
        for phase in ("l1", "l2", "l3"):
            fields[probatio.Required(f"{direction}_{phase}_cap_w")] = float
    fields.update(
        {
            probatio.Optional("pv_entity", default=""): str,
            probatio.Optional("pv_latitude"): float,
            probatio.Optional("pv_longitude"): float,
            probatio.Optional("pv_capacity_kwp"): float,
            probatio.Optional("pv_tilt_degrees"): float,
            probatio.Optional("pv_azimuth_degrees"): float,
            probatio.Optional("pv_losses_percent"): float,
        }
    )
    return probatio.Schema(fields)
