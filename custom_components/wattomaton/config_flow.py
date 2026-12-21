import ipaddress
from dataclasses import asdict

import probatio

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.selector import NumberSelector, SelectSelector, TextSelector

from .adapters import create_battery_adapter
from .adapters.zendure import (
    BatteryConnectionError,
    BatteryProtocolError,
    UnsupportedBatteryModel,
    ZendureConfiguration,
)
from .battery import BatteryConfiguration
from .const import (
    BATTERIES_OPTION,
    DOMAIN,
    MODEL_ZENDURE_3000_MIX,
    PROVIDER_ZENDURE,
)


class WattomatonConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Provide the user-triggered flow for adding batteries."""
        return WattomatonOptionsFlow()

    async def async_step_user(self, user_input: dict | None = None):
        """Configure input sources and the shared import/export grid power limit."""
        data_schema = probatio.Schema(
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
                probatio.Required("max_grid_power_kw"): NumberSelector(
                    {
                        "min": 0,
                        "step": "any",
                        "unit_of_measurement": "kW",
                    }
                ),
            }
        )

        if user_input is not None:
            if user_input["max_grid_power_kw"] <= 0:
                return self.async_show_form(
                    step_id="user",
                    data_schema=data_schema,
                    errors={"max_grid_power_kw": "invalid_grid_power"},
                )
            entry_data = {
                **user_input,
                "import_price_field": "price_tax_included",
                "export_compensation_source": "price_tax_excluded",
                "time_zone": self.hass.config.time_zone,
            }
            return self.async_create_entry(title="Wattomaton", data=entry_data)

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
        )


class WattomatonOptionsFlow(config_entries.OptionsFlowWithReload):
    """Add and persist batteries without coupling setup to a provider API."""

    async def async_step_init(self, user_input: dict | None = None):
        """Discover one battery, validate its settings, and save it."""
        data_schema = _battery_data_schema()
        if user_input is None:
            return self.async_show_form(step_id="init", data_schema=data_schema)

        errors = _validate_shared_settings(user_input)
        try:
            ipaddress.ip_address(user_input["host"])
        except ValueError:
            errors["base"] = "invalid_host"
        if errors:
            return self.async_show_form(
                step_id="init",
                data_schema=data_schema,
                errors=errors,
            )

        draft = BatteryConfiguration(
            battery_id="",
            provider=user_input["provider"],
            capacity_kwh=float(user_input["capacity_kwh"]),
            min_soc_percent=float(user_input["min_soc_percent"]),
            max_soc_percent=float(user_input["max_soc_percent"]),
            max_charge_power_kw=float(user_input["max_charge_power_kw"]),
            max_discharge_power_kw=float(user_input["max_discharge_power_kw"]),
            charge_efficiency=float(user_input["charge_efficiency"]),
            discharge_efficiency=float(user_input["discharge_efficiency"]),
        )

        try:
            provider_configuration = asdict(
                ZendureConfiguration(
                    model=user_input["model"],
                    host=user_input["host"],
                    port=int(user_input["port"]),
                    serial_number="",
                    product_name="",
                    software_version=None,
                )
            )
            discovery = await create_battery_adapter(
                self.hass, draft, provider_configuration
            ).async_discover()
        except BatteryConnectionError:
            return self.async_show_form(
                step_id="init",
                data_schema=data_schema,
                errors={"base": "cannot_connect"},
            )
        except UnsupportedBatteryModel:
            return self.async_show_form(
                step_id="init",
                data_schema=data_schema,
                errors={"base": "unsupported_model"},
            )
        except BatteryProtocolError:
            return self.async_show_form(
                step_id="init",
                data_schema=data_schema,
                errors={"base": "invalid_device_response"},
            )

        if draft.max_charge_power_kw > discovery.max_charge_power_kw:
            errors["max_charge_power_kw"] = "exceeds_hardware_limit"
        if draft.max_discharge_power_kw > discovery.max_discharge_power_kw:
            errors["max_discharge_power_kw"] = "exceeds_hardware_limit"
        if errors:
            return self.async_show_form(
                step_id="init",
                data_schema=data_schema,
                errors=errors,
            )

        battery_id = f"{draft.provider}:{discovery.serial_number}"
        existing_batteries = self.config_entry.options.get(BATTERIES_OPTION, [])
        if any(item["battery_id"] == battery_id for item in existing_batteries):
            return self.async_show_form(
                step_id="init",
                data_schema=data_schema,
                errors={"base": "already_configured"},
            )

        saved_battery = {
            **draft.as_mapping(),
            "battery_id": battery_id,
            "provider_configuration": asdict(
                ZendureConfiguration(
                    model=user_input["model"],
                    host=user_input["host"],
                    port=int(user_input["port"]),
                    serial_number=discovery.serial_number,
                    product_name=discovery.product_name,
                    software_version=discovery.software_version,
                )
            ),
        }
        options = dict(self.config_entry.options)
        options[BATTERIES_OPTION] = [
            *existing_batteries,
            saved_battery,
        ]
        return self.async_create_entry(title="", data=options)


def _battery_data_schema() -> probatio.Schema:
    """Define provider selection and shared settings with ZenSDK SoC bounds."""
    return probatio.Schema(
        {
            probatio.Required("provider"): SelectSelector(
                {
                    "options": [PROVIDER_ZENDURE],
                    "translation_key": "battery_provider",
                }
            ),
            probatio.Required("model"): SelectSelector(
                {
                    "options": [MODEL_ZENDURE_3000_MIX],
                    "translation_key": "battery_model",
                }
            ),
            probatio.Required("host"): TextSelector(),
            probatio.Required("port"): NumberSelector(
                {"min": 1, "max": 65535, "mode": "box"}
            ),
            probatio.Required("capacity_kwh"): NumberSelector(
                {"step": "any", "unit_of_measurement": "kWh"}
            ),
            probatio.Required("min_soc_percent"): NumberSelector(
                {"step": "any", "unit_of_measurement": "%"}
            ),
            probatio.Required("max_soc_percent"): NumberSelector(
                {"step": "any", "unit_of_measurement": "%"}
            ),
            probatio.Required("max_charge_power_kw"): NumberSelector(
                {"step": "any", "unit_of_measurement": "kW"}
            ),
            probatio.Required("max_discharge_power_kw"): NumberSelector(
                {"step": "any", "unit_of_measurement": "kW"}
            ),
            probatio.Required("charge_efficiency"): NumberSelector(
                {"step": "any"}
            ),
            probatio.Required("discharge_efficiency"): NumberSelector(
                {"step": "any"}
            ),
        }
    )


def _validate_shared_settings(user_input: dict) -> dict[str, str]:
    """Validate shared battery constraints before contacting the provider."""
    errors = {}
    if user_input["capacity_kwh"] <= 0:
        errors["capacity_kwh"] = "invalid_capacity"
    if not 0 <= user_input["min_soc_percent"] <= 50:
        errors["min_soc_percent"] = "invalid_soc"
    if not 70 <= user_input["max_soc_percent"] <= 100:
        errors["max_soc_percent"] = "invalid_soc"
    if user_input["min_soc_percent"] >= user_input["max_soc_percent"]:
        errors["base"] = "invalid_soc_order"
    if user_input["max_charge_power_kw"] <= 0:
        errors["max_charge_power_kw"] = "invalid_power"
    if user_input["max_discharge_power_kw"] <= 0:
        errors["max_discharge_power_kw"] = "invalid_power"
    if not 0 < user_input["charge_efficiency"] <= 1:
        errors["charge_efficiency"] = "invalid_efficiency"
    if not 0 < user_input["discharge_efficiency"] <= 1:
        errors["discharge_efficiency"] = "invalid_efficiency"
    return errors
