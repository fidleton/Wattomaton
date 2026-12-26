"""Development-only simulated battery and HomeWizard P1 entities.

This component lives outside ``custom_components`` and is mounted into the
development Home Assistant instance separately. HACS therefore does not ship
the simulator, and it has no connection to a physical battery.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

DOMAIN = "wattomaton_dev_simulator"
PLATFORMS = ("sensor", "number")
READING_KEYS = (
    "battery_power_w",
    "l1_power_w",
    "l2_power_w",
    "l3_power_w",
)
INITIAL_READINGS: dict[str, int] = {key: 0 for key in READING_KEYS}
_LOGGER = logging.getLogger(__name__)


class SimulatorCoordinator(DataUpdateCoordinator[dict[str, int]]):
    """Hold simulated readings and notify sensor entities when controls change."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="Wattomaton development simulator",
            update_interval=None,
        )
        self.data = dict(INITIAL_READINGS)

    def set_reading(self, key: str, value: int) -> None:
        """Publish a local simulated value; no hardware adapter is involved."""
        if key not in READING_KEYS:
            raise ValueError(f"Unknown simulator reading: {key}")
        if not -5000 <= value <= 5000:
            raise ValueError("Simulator readings must be between -5000 W and 5000 W")
        self.async_set_updated_data({**self.data, key: value})


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Start the dev-only number controls and sensor entities for this entry."""
    coordinator = SimulatorCoordinator(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, list(PLATFORMS))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload both entity platforms and remove this entry's simulated readings."""
    if not await hass.config_entries.async_unload_platforms(entry, list(PLATFORMS)):
        return False
    hass.data[DOMAIN].pop(entry.entry_id, None)
    return True
