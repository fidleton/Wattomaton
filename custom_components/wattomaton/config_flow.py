import probatio

from homeassistant import config_entries
from homeassistant.helpers.selector import NumberSelector, SelectSelector, TextSelector

from .const import DOMAIN


class WattomatonConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Configure input sources and the shared import/export grid power limit."""
        data_schema = probatio.Schema(
            {
                probatio.Required("price_source"): SelectSelector(
                    {
                        "options": ["zonneplan"],
                        "translation_key": "price_source",
                    }
                ),
                probatio.Required("homewizard_ip_address"): TextSelector(),
                probatio.Required("pv_forecast_source"): SelectSelector(
                    {
                        "options": ["open_meteo"],
                        "translation_key": "pv_forecast_source",
                    }
                ),
                probatio.Required("max_grid_power_kw"): NumberSelector(
                    {
                        "min": 0,
                        "step": "any",
                        "unit_of_measurement": "kW",
                    }
                ),
            }
        )

        if user_input is not None:
            if user_input["max_grid_power_kw"] <= 0:
                return self.async_show_form(
                    step_id="user",
                    data_schema=data_schema,
                    errors={"max_grid_power_kw": "invalid_grid_power"},
                )
            entry_data = {
                **user_input,
                "import_price_field": "price_tax_included",
                "export_compensation_source": "price_tax_excluded",
                "time_zone": self.hass.config.time_zone,
            }
            return self.async_create_entry(title="Wattomaton", data=entry_data)

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
        )
