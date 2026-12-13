import voluptuous as vol

from homeassistant import config_entries

from .const import DOMAIN


class WattomatonConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        if user_input is not None:
            return self.async_create_entry(title="Wattomaton", data={})

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({}),
        )
