"""Test-only controllable battery and HomeWizard phase state fixture.

This module is intentionally outside ``custom_components``: it can support HA
development tests without making a simulated battery selectable in production.
"""

from homeassistant.core import HomeAssistant


class SimulatedBatteryAndP1:
    """Publish battery power and three controllable HomeWizard-style phase readings."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def async_set(
        self,
        *,
        battery_power_w: int = 0,
        l1_power_w: int = 0,
        l2_power_w: int = 0,
        l3_power_w: int = 0,
    ) -> None:
        """Update fixture states using contract signs: battery discharge and grid import are positive."""
        values = {
            "sensor.test_battery_power": (battery_power_w, "W", "power"),
            "sensor.test_p1_l1_power": (l1_power_w, "W", "power"),
            "sensor.test_p1_l2_power": (l2_power_w, "W", "power"),
            "sensor.test_p1_l3_power": (l3_power_w, "W", "power"),
        }
        for entity_id, (value, unit, device_class) in values.items():
            self.hass.states.async_set(
                entity_id,
                str(value),
                {"unit_of_measurement": unit, "device_class": device_class},
            )
