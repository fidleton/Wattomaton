"""Home Assistant lifecycle for Wattomaton config entries."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .configuration import validate_input_configuration
from .coordinator import WattomatonCoordinator

DOMAIN = "wattomaton"
PLATFORMS = ("sensor",)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Initialize shared entry storage for YAML and UI setup paths."""
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Validate stored inputs and start read-only telemetry/history sensors."""
    configuration = validate_input_configuration(dict(entry.data))
    coordinator = WattomatonCoordinator(hass, entry, configuration)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, list(PLATFORMS))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Stop entity updates before discarding entry-local runtime state."""
    if not await hass.config_entries.async_unload_platforms(entry, list(PLATFORMS)):
        return False
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return True
