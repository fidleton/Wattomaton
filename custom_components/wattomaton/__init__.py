"""Home Assistant lifecycle for Wattomaton config entries."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

DOMAIN = "wattomaton"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Initialize shared entry storage for YAML and UI setup paths."""
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Register an entry's runtime slot; later stages attach coordinator data here."""
    # Keep one slot per config entry so unload can remove only its own runtime.
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {}
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Drop runtime state after Home Assistant has stopped the entry's platforms."""
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return True
