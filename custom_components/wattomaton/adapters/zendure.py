"""Zendure SolarFlow 3000 Mix AC+ adapter for the ZenSDK local HTTP API."""

import asyncio
import ipaddress
import json
import math
from dataclasses import dataclass
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..battery import BatteryConfiguration, BatteryDiscovery, BatteryStatus

REQUEST_TIMEOUT = 10
MODEL_API_NAME = "solarFlow3000MixAC+"


@dataclass(frozen=True)
class ZendureConfiguration:
    """Store local endpoint and discovered identity for a Zendure battery."""

    model: str
    host: str
    port: int
    serial_number: str
    product_name: str
    software_version: str | None


@dataclass(frozen=True)
class ZendureBatteryDiscovery(BatteryDiscovery):
    """Keep serial and firmware identity specific to the Zendure adapter."""

    serial_number: str
    product_name: str
    software_version: str | None


class BatteryConnectionError(Exception):
    """Indicate that the local battery API could not be reached."""


class BatteryProtocolError(Exception):
    """Indicate that the local API returned an unusable payload."""


class UnsupportedBatteryModel(Exception):
    """Indicate that the discovered device is not the selected model."""


class ZendureSolarFlow3000MixAdapter:
    """Discover, read, and control a SolarFlow 3000 Mix through ZenSDK."""

    def __init__(
        self,
        hass: HomeAssistant,
        configuration: BatteryConfiguration,
        provider_configuration: ZendureConfiguration,
    ) -> None:
        """Store the endpoint and configured control bounds."""
        self._session = async_get_clientsession(hass)
        self._configuration = configuration
        self._provider_configuration = provider_configuration
        parsed_host = ipaddress.ip_address(provider_configuration.host)
        self._base_url = (
            f"http://[{parsed_host}]:{provider_configuration.port}"
            if parsed_host.version == 6
            else f"http://{parsed_host}:{provider_configuration.port}"
        )

    async def async_discover(self) -> ZendureBatteryDiscovery:
        """Read the report endpoint and verify identity and hardware limits."""
        properties = await self._async_read_properties()
        serial_number = properties.get("sn")
        if not isinstance(serial_number, str) or not serial_number:
            raise BatteryProtocolError("The device report has no serial number")

        reported_model = properties.get("product") or properties.get("productName")
        if reported_model and _normalize_model(str(reported_model)) != _normalize_model(
            MODEL_API_NAME
        ):
            raise UnsupportedBatteryModel(
                f"Expected {MODEL_API_NAME}, received {reported_model}"
            )

        return ZendureBatteryDiscovery(
            serial_number=serial_number,
            product_name=MODEL_API_NAME,
            software_version=_optional_string(properties.get("softVersion")),
            max_charge_power_kw=_positive_power_kw(
                properties.get("chargeMaxLimit"),
                "chargeMaxLimit",
            ),
            max_discharge_power_kw=_positive_power_kw(
                properties.get("inverseMaxPower"),
                "inverseMaxPower",
            ),
        )

    async def async_get_status(self) -> BatteryStatus:
        """Convert ZenSDK report values to the common battery units."""
        properties = await self._async_read_properties()
        return BatteryStatus(
            soc_percent=_report_number(properties, "electricLevel"),
            charge_power_kw=_report_number(properties, "outputPackPower") / 1000,
            discharge_power_kw=_report_number(properties, "packInputPower") / 1000,
        )

    async def async_set_power(self, power_kw: float) -> None:
        """Apply signed planner power using ZenSDK's charge/discharge fields."""
        if not math.isfinite(power_kw):
            raise ValueError("Battery power must be finite")
        if power_kw > self._configuration.max_charge_power_kw:
            raise ValueError("Requested charge power exceeds the configured limit")
        if -power_kw > self._configuration.max_discharge_power_kw:
            raise ValueError("Requested discharge power exceeds the configured limit")

        if power_kw > 0:
            properties = {"acMode": 1, "inputLimit": round(power_kw * 1000)}
        elif power_kw < 0:
            properties = {"acMode": 2, "outputLimit": round(-power_kw * 1000)}
        else:
            properties = {"acMode": 1, "inputLimit": 0, "outputLimit": 0}

        await self._async_write_properties(properties)

    async def _async_read_properties(self) -> dict[str, Any]:
        """Fetch and validate the properties object returned by ZenSDK."""
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                async with self._session.get(
                    f"{self._base_url}/properties/report"
                ) as response:
                    response.raise_for_status()
                    payload = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError) as err:
            raise BatteryConnectionError("Could not read the Zendure report") from err

        if not isinstance(payload, dict) or not isinstance(
            payload.get("properties"), dict
        ):
            raise BatteryProtocolError("The Zendure report has no properties object")
        return payload["properties"]

    async def _async_write_properties(self, properties: dict[str, int]) -> None:
        """Send a ZenSDK property write for the discovered device serial."""
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                async with self._session.post(
                    f"{self._base_url}/properties/write",
                    json={
                        "sn": self._provider_configuration.serial_number,
                        "properties": properties,
                    },
                ) as response:
                    response.raise_for_status()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise BatteryConnectionError("Could not write Zendure properties") from err


def _normalize_model(value: str) -> str:
    """Normalize model spelling variations before comparing API identity."""
    return "".join(character for character in value.casefold() if character.isalnum())


def _optional_string(value: object) -> str | None:
    """Return a non-empty provider value as text."""
    if value is None or value == "":
        return None
    return str(value)


def _positive_power_kw(value: object, field: str) -> float:
    """Convert a positive ZenSDK watt limit to kilowatts."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BatteryProtocolError(f"The Zendure report has no numeric {field}")
    power_kw = float(value) / 1000
    if not math.isfinite(power_kw) or power_kw <= 0:
        raise BatteryProtocolError(f"The Zendure report has an invalid {field}")
    return power_kw


def _report_number(properties: dict[str, Any], field: str) -> float:
    """Read one finite numeric status property from a ZenSDK report."""
    value = properties.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BatteryProtocolError(f"The Zendure report has no numeric {field}")
    number = float(value)
    if not math.isfinite(number):
        raise BatteryProtocolError(f"The Zendure report has an invalid {field}")
    return number
