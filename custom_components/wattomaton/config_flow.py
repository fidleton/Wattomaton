import probatio

from homeassistant import config_entries
from homeassistant.helpers.selector import SelectSelector, TextSelector

from .const import DOMAIN


class WattomatonConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Configure the required electricity, load, and PV data sources."""
        if user_input is not None:
            return self.async_create_entry(title="Wattomaton", data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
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
                }
            ),
        )
