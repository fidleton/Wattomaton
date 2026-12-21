"""Factory for provider-specific battery adapters."""

from homeassistant.core import HomeAssistant

from ..battery import BatteryConfiguration
from ..const import MODEL_ZENDURE_3000_MIX, PROVIDER_ZENDURE
from .zendure import ZendureConfiguration, ZendureSolarFlow3000MixAdapter


def create_battery_adapter(
    hass: HomeAssistant,
    configuration: BatteryConfiguration,
    provider_configuration: dict,
) -> ZendureSolarFlow3000MixAdapter:
    """Create the provider adapter from generic and provider-specific settings."""
    if configuration.provider == PROVIDER_ZENDURE and (
        provider_configuration.get("model") == MODEL_ZENDURE_3000_MIX
    ):
        return ZendureSolarFlow3000MixAdapter(
            hass,
            configuration,
            ZendureConfiguration(**provider_configuration),
        )
    raise ValueError(
        f"Unsupported battery provider/model: "
        f"{configuration.provider}/{provider_configuration.get('model')}"
    )
