"""Config flow for explicitly adding the local development simulator."""

from homeassistant import config_entries

from . import DOMAIN


class WattomatonSimulatorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create one local simulator entry without asking for device details."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Finish setup immediately; all readings begin at zero watts."""
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(title="Wattomaton Development Simulator", data={})
