"""Config flow for creating the single Wattomaton integration entry."""

import probatio

from homeassistant import config_entries

from . import DOMAIN


class WattomatonConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Offer a minimal, stable entry until device configuration arrives in HME-03."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Create one named entry; the singleton check prevents duplicate runtimes."""
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")

        if user_input is not None:
            name = user_input["name"].strip() or "Wattomaton"
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=name, data={"name": name})

        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {probatio.Optional("name", default="Wattomaton"): str}
            ),
        )
