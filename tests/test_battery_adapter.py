"""Tests for the provider-neutral battery adapter contract and ZenSDK adapter."""

import pytest

from custom_components.wattomaton.adapters import create_battery_adapter
from custom_components.wattomaton.adapters.zendure import (
    BatteryProtocolError,
    UnsupportedBatteryModel,
    ZendureConfiguration,
    ZendureSolarFlow3000MixAdapter,
)
from custom_components.wattomaton.battery import BatteryConfiguration, BatteryDiscovery
from custom_components.wattomaton.const import MODEL_ZENDURE_3000_MIX, PROVIDER_ZENDURE


class FakeResponse:
    """Provide an async HTTP response for the adapter's local API calls."""

    def __init__(self, payload):
        """Store the JSON payload exposed by this response."""
        self.payload = payload

    async def __aenter__(self):
        """Allow the fake response to be used as an aiohttp context manager."""
        return self

    async def __aexit__(self, *exc_info):
        """Complete the fake response context without suppressing errors."""
        return False

    def raise_for_status(self):
        """Model a successful HTTP status."""

    async def json(self):
        """Return the configured JSON payload."""
        return self.payload


class FakeSession:
    """Capture requests sent through the ZenSDK adapter."""

    def __init__(self, payload):
        """Set up a report payload and an empty write-request collection."""
        self.payload = payload
        self.get_url = None
        self.post_requests = []

    def get(self, url):
        """Return the report payload for the requested endpoint."""
        self.get_url = url
        return FakeResponse(self.payload)

    def post(self, url, *, json):
        """Capture a write request and return a successful response."""
        self.post_requests.append((url, json))
        return FakeResponse({})


def _configuration() -> BatteryConfiguration:
    """Return one valid configured SolarFlow battery."""
    return BatteryConfiguration(
        battery_id="zendure:TEST-SERIAL",
        provider=PROVIDER_ZENDURE,
        capacity_kwh=3.0,
        min_soc_percent=10,
        max_soc_percent=100,
        max_charge_power_kw=2.4,
        max_discharge_power_kw=3.0,
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
    )


def test_battery_configuration_contains_only_shared_battery_values():
    """Keep endpoint and provider identity fields out of planner settings."""
    assert set(_configuration().as_mapping()) == {
        "battery_id",
        "provider",
        "capacity_kwh",
        "min_soc_percent",
        "max_soc_percent",
        "max_charge_power_kw",
        "max_discharge_power_kw",
        "charge_efficiency",
        "discharge_efficiency",
    }


def test_battery_discovery_contains_only_shared_capabilities():
    """Keep provider identity fields out of the planner-facing discovery."""
    assert set(BatteryDiscovery.__dataclass_fields__) == {
        "max_charge_power_kw",
        "max_discharge_power_kw",
    }


async def test_zendure_adapter_discovers_reads_and_controls_device(
    hass, monkeypatch
):
    """Use ZenSDK report and write routes through the shared adapter shape."""
    session = FakeSession(
        {
            "properties": {
                "sn": "TEST-SERIAL",
                "product": "solarFlow3000MixAC+",
                "softVersion": "1.2.3",
                "chargeMaxLimit": 2400,
                "inverseMaxPower": 3000,
                "electricLevel": 75,
                "outputPackPower": 1000,
                "packInputPower": 250,
            }
        }
    )
    monkeypatch.setattr(
        "custom_components.wattomaton.adapters.zendure.async_get_clientsession",
        lambda hass: session,
    )
    adapter = create_battery_adapter(
        hass,
        _configuration(),
        {"model": MODEL_ZENDURE_3000_MIX, "host": "192.0.2.10", "port": 80, "serial_number": "TEST-SERIAL", "product_name": "solarFlow3000MixAC+", "software_version": "1.0"},
    )

    discovery = await adapter.async_discover()
    status = await adapter.async_get_status()
    await adapter.async_set_power(1.25)
    await adapter.async_set_power(-2.0)

    assert discovery.serial_number == "TEST-SERIAL"
    assert discovery.max_charge_power_kw == 2.4
    assert discovery.max_discharge_power_kw == 3.0
    assert status.soc_percent == 75
    assert status.charge_power_kw == 1
    assert status.discharge_power_kw == 0.25
    assert session.get_url == "http://192.0.2.10:80/properties/report"
    assert session.post_requests == [
        (
            "http://192.0.2.10:80/properties/write",
            {
                "sn": "TEST-SERIAL",
                "properties": {"acMode": 1, "inputLimit": 1250},
            },
        ),
        (
            "http://192.0.2.10:80/properties/write",
            {
                "sn": "TEST-SERIAL",
                "properties": {"acMode": 2, "outputLimit": 2000},
            },
        ),
    ]


async def test_zendure_adapter_rejects_unexpected_report_model(hass, monkeypatch):
    """Reject a device report that identifies a different product."""
    session = FakeSession({"properties": {"sn": "OTHER", "product": "OtherModel"}})
    monkeypatch.setattr(
        "custom_components.wattomaton.adapters.zendure.async_get_clientsession",
        lambda hass: session,
    )
    adapter = ZendureSolarFlow3000MixAdapter(
        hass, _configuration(), ZendureConfiguration(MODEL_ZENDURE_3000_MIX, "192.0.2.10", 80, "TEST-SERIAL", "solarFlow3000MixAC+", "1.0")
    )

    with pytest.raises(UnsupportedBatteryModel, match="Expected solarFlow3000MixAC+"):
        await adapter.async_discover()


async def test_zendure_adapter_requires_reported_hardware_limits(hass, monkeypatch):
    """Do not invent hardware power limits when the report omits them."""
    session = FakeSession({"properties": {"sn": "TEST-SERIAL"}})
    monkeypatch.setattr(
        "custom_components.wattomaton.adapters.zendure.async_get_clientsession",
        lambda hass: session,
    )
    adapter = ZendureSolarFlow3000MixAdapter(
        hass, _configuration(), ZendureConfiguration(MODEL_ZENDURE_3000_MIX, "192.0.2.10", 80, "TEST-SERIAL", "solarFlow3000MixAC+", "1.0")
    )

    with pytest.raises(BatteryProtocolError, match="chargeMaxLimit"):
        await adapter.async_discover()
