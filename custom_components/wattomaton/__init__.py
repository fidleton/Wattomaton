from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .adapters import create_battery_adapter
from .battery import BatteryAdapter, BatteryConfiguration
from .const import DOMAIN


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Initialize integration runtime storage."""
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load saved batteries and register each as a Home Assistant device."""
    battery_adapters: dict[str, BatteryAdapter] = {}
    device_registry = dr.async_get(hass)
    for saved_battery in entry.options.get("batteries", []):
        configuration = BatteryConfiguration.from_mapping(
            {key: value for key, value in saved_battery.items() if key != "provider_configuration"}
        )
        provider_configuration = saved_battery["provider_configuration"]
        battery_adapters[configuration.battery_id] = create_battery_adapter(
            hass,
            configuration,
            provider_configuration,
        )
        device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, configuration.battery_id)},
            manufacturer="Zendure",
            model=provider_configuration["product_name"],
            model_id=provider_configuration["model"],
            name=f"Zendure {provider_configuration['product_name']}",
            serial_number=provider_configuration["serial_number"],
            sw_version=provider_configuration["software_version"],
        )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = battery_adapters
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Release the provider adapters associated with an unloaded entry."""
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return True
