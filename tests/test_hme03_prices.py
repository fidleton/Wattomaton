"""Regression tests for the first HME-03 price normalization slice."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from custom_components.wattomaton.prices import (
    DirectionalTariff,
    PriceDataError,
    TariffAdjustments,
    async_fetch_nordpool_prices,
    normalize_nordpool_response,
)
from custom_components.wattomaton.pv import (
    PVSystem,
    async_fetch_open_meteo_pv,
    normalize_open_meteo_pv,
)


FIXTURES = Path(__file__).parent / "fixtures" / "hme01"


def _fixture(name: str) -> dict:
    """Load synthetic contract data used to keep normalization reproducible."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _tariffs() -> TariffAdjustments:
    """Use distinct import/export values to catch accidental sharing."""
    return TariffAdjustments(
        import_tariff=DirectionalTariff(0.1, 21, 0.02),
        export_tariff=DirectionalTariff(0, 0, -0.01),
    )


def test_normalizes_negative_price_and_directional_adjustments() -> None:
    """Currency/MWh conversion and the six separate adjustment values apply."""
    fixture = _fixture("nordpool_quarter_hourly.json")
    prices = normalize_nordpool_response(
        fixture["response"],
        area="NL",
        currency="EUR",
        start=datetime.fromisoformat("2026-03-29T01:00:00+00:00"),
        end=datetime.fromisoformat("2026-03-29T01:15:00+00:00"),
        tariffs=_tariffs(),
    )

    assert prices[0].spot_price_per_kwh == -0.04
    assert prices[0].import_price_per_kwh == pytest.approx(0.0968)
    assert prices[0].export_price_per_kwh == pytest.approx(-0.05)


def test_expands_one_hour_into_four_quarter_hour_records() -> None:
    """An aligned hourly market value is repeated over its four planner slots."""
    fixture = _fixture("nordpool_hourly_resolution.json")
    prices = normalize_nordpool_response(
        fixture["response"],
        area="NL",
        currency=fixture["currency"],
        start=datetime.fromisoformat("2026-01-05T10:00:00+00:00"),
        end=datetime.fromisoformat("2026-01-05T11:00:00+00:00"),
        tariffs=_tariffs(),
    )

    assert [price.timestamp.isoformat() for price in prices] == fixture[
        "expected_quarter_hour_slots"
    ]
    assert [price.spot_price_per_kwh for price in prices] == [0.3205] * 4


def test_rejects_missing_price_coverage() -> None:
    """A gap remains an error instead of being silently filled with zero."""
    fixture = _fixture("nordpool_quarter_hourly.json")
    with pytest.raises(PriceDataError, match="missing"):
        normalize_nordpool_response(
            fixture["response"],
            area="NL",
            currency="EUR",
            start=datetime.fromisoformat("2026-03-29T01:00:00+00:00"),
            end=datetime.fromisoformat("2026-03-29T01:45:00+00:00"),
            tariffs=_tariffs(),
        )


@pytest.mark.parametrize(
    "updates, message",
    [
        ({"end": "2026-01-05T10:20:00+00:00"}, "unsupported duration"),
        ({"start": "2026-01-05T10:00:00"}, "Malformed"),
        ({"price": float("nan")}, "invalid price"),
    ],
)
def test_rejects_bad_interval_fields(updates: dict, message: str) -> None:
    """Malformed timing and non-finite market values cannot reach planning."""
    response = {
        "NL": [
            {
                "start": "2026-01-05T10:00:00+00:00",
                "end": "2026-01-05T10:15:00+00:00",
                "price": 20,
                **updates,
            }
        ]
    }
    with pytest.raises(PriceDataError, match=message):
        normalize_nordpool_response(
            response,
            area="NL",
            currency="EUR",
            start=datetime(2026, 1, 5, 10, tzinfo=timezone.utc),
            end=datetime(2026, 1, 5, 10, 15, tzinfo=timezone.utc),
            tariffs=_tariffs(),
        )


def test_rejects_duplicate_and_unrequested_area_data() -> None:
    """Overlaps and wrong area selection are reported as source errors."""
    quarter = {
        "start": "2026-01-05T10:00:00+00:00",
        "end": "2026-01-05T10:15:00+00:00",
        "price": 20,
    }
    with pytest.raises(PriceDataError, match="Overlapping"):
        normalize_nordpool_response(
            {"NL": [quarter, quarter]},
            area="NL",
            currency="EUR",
            start=datetime(2026, 1, 5, 10, tzinfo=timezone.utc),
            end=datetime(2026, 1, 5, 10, 15, tzinfo=timezone.utc),
            tariffs=_tariffs(),
        )
    with pytest.raises(PriceDataError, match="missing area"):
        normalize_nordpool_response(
            {"SE3": [quarter]},
            area="NL",
            currency="EUR",
            start=datetime(2026, 1, 5, 10, tzinfo=timezone.utc),
            end=datetime(2026, 1, 5, 10, 15, tzinfo=timezone.utc),
            tariffs=_tariffs(),
        )


def test_tariff_rejects_invalid_vat_but_allows_signed_fees_and_zero() -> None:
    """Explicit zero is valid, signed fees work, and VAT stays bounded."""
    assert DirectionalTariff(0, 0, 0).effective_price(-0.1) == -0.1
    assert DirectionalTariff(-0.02, 10, -0.01).effective_price(0.1) == pytest.approx(0.077)
    with pytest.raises(PriceDataError, match="VAT"):
        DirectionalTariff(0, 101, 0)


class FakeNordPoolServices:
    """Return realistic area-keyed responses while recording action requests."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def has_service(self, domain: str, service: str) -> bool:
        """Expose the Nord Pool action as registered by a loaded config entry."""
        return (domain, service) == ("nordpool", "get_prices_for_date")

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict,
        *,
        blocking: bool,
        return_response: bool,
    ) -> dict:
        """Provide adjacent source slots split over two local market dates."""
        self.calls.append(
            {
                "domain": domain,
                "service": service,
                "data": service_data,
                "blocking": blocking,
                "return_response": return_response,
            }
        )
        if service_data["date"] == "2026-12-25":
            start = "2026-12-25T22:30:00+00:00"
        else:
            start = "2026-12-25T23:00:00+00:00"
        interval_start = datetime.fromisoformat(start)
        intervals = []
        stop = (
            datetime.fromisoformat("2026-12-25T23:00:00+00:00")
            if service_data["date"] == "2026-12-25"
            else datetime.fromisoformat("2026-12-26T00:30:00+00:00")
        )
        while interval_start < stop:
            interval_end = interval_start + timedelta(minutes=15)
            intervals.append(
                {
                    "start": interval_start.isoformat(),
                    "end": interval_end.isoformat(),
                    "price": 100,
                }
            )
            interval_start = interval_end
        return {"NL": intervals}


class FakeNordPoolHass:
    """Expose the HA config, entry lookup, and service APIs used by the adapter."""

    def __init__(self) -> None:
        self.config = type("Config", (), {"time_zone": "Europe/Amsterdam"})()
        entry = type("Entry", (), {"domain": "nordpool"})()
        self.config_entries = type(
            "ConfigEntries",
            (),
            {"async_get_entry": lambda _self, entry_id: entry if entry_id == "np-1" else None},
        )()
        self.services = FakeNordPoolServices()


@pytest.mark.asyncio
async def test_action_adapter_queries_local_dates_and_normalizes_response() -> None:
    """A UTC horizon crossing local midnight requests both market dates."""
    hass = FakeNordPoolHass()
    prices = await async_fetch_nordpool_prices(
        hass,
        config_entry_id="np-1",
        area="NL",
        currency="EUR",
        start=datetime.fromisoformat("2026-12-25T22:30:00+00:00"),
        end=datetime.fromisoformat("2026-12-26T00:30:00+00:00"),
        tariffs=_tariffs(),
    )

    assert len(prices) == 8
    assert all(price.spot_price_per_kwh == 0.1 for price in prices)
    assert [call["data"]["date"] for call in hass.services.calls] == [
        "2026-12-25",
        "2026-12-26",
    ]
    assert all(call["blocking"] and call["return_response"] for call in hass.services.calls)


@pytest.mark.asyncio
async def test_action_adapter_rejects_unavailable_config_entry() -> None:
    """A stale entry reference fails before making an action call."""
    hass = FakeNordPoolHass()
    with pytest.raises(PriceDataError, match="config entry"):
        await async_fetch_nordpool_prices(
            hass,
            config_entry_id="missing",
            area="NL",
            currency="EUR",
            start=datetime.fromisoformat("2026-12-25T22:30:00+00:00"),
            end=datetime.fromisoformat("2026-12-26T00:30:00+00:00"),
            tariffs=_tariffs(),
        )
    assert hass.services.calls == []


def test_open_meteo_15_minute_radiation_becomes_pv_interval_energy() -> None:
    """Tilted 15-minute W/m² values use capacity and configured loss values."""
    fixture = _fixture("open_meteo_radiation.json")
    response = {
        "timezone": fixture["timezone"],
        "minutely_15_units": fixture["minutely_15_units"],
        "minutely_15": fixture["minutely_15"],
    }
    forecast = normalize_open_meteo_pv(
        response,
        system=PVSystem(5, 35, 0, 10),
        start=datetime.fromisoformat("2026-03-29T00:30:00+00:00"),
        end=datetime.fromisoformat("2026-03-29T01:00:00+00:00"),
    )

    assert [item.pv_kwh for item in forecast] == pytest.approx([0, 0.00225])
    assert {item.source_resolution for item in forecast} == {"15-minute"}


def test_open_meteo_hourly_energy_is_evenly_split_and_labelled() -> None:
    """Hourly-only forecasts are split evenly across four quarter-hour slots."""
    fixture = _fixture("open_meteo_radiation.json")
    response = {
        "timezone": fixture["timezone"],
        "hourly_units": fixture["hourly_units"],
        "hourly": fixture["hourly"],
    }
    forecast = normalize_open_meteo_pv(
        response,
        system=PVSystem(5, 35, 0, 10),
        start=datetime.fromisoformat("2026-03-29T00:00:00+00:00"),
        end=datetime.fromisoformat("2026-03-29T01:00:00+00:00"),
    )

    assert len(forecast) == 4
    assert [item.pv_kwh for item in forecast] == pytest.approx([0.0135] * 4)
    assert {item.source_resolution for item in forecast} == {"hourly"}


def test_open_meteo_gap_and_invalid_pv_configuration_are_rejected() -> None:
    """Missing radiation slots and impossible PV assumptions remain errors."""
    fixture = _fixture("open_meteo_radiation.json")
    response = {
        "timezone": fixture["timezone"],
        "minutely_15_units": fixture["minutely_15_units"],
        "minutely_15": fixture["minutely_15"],
    }
    with pytest.raises(PriceDataError, match="missing"):
        normalize_open_meteo_pv(
            response,
            system=PVSystem(5, 35, 0, 10),
            start=datetime.fromisoformat("2026-03-29T00:30:00+00:00"),
            end=datetime.fromisoformat("2026-03-29T01:30:00+00:00"),
        )
    with pytest.raises(PriceDataError, match="capacity"):
        PVSystem(0, 35, 0, 10)


def test_open_meteo_unix_times_are_normalized_as_utc() -> None:
    """Unix timestamps preserve absolute interval order around DST changes."""
    response = {
        "minutely_15_units": {"global_tilted_irradiance": "W/m²"},
        "minutely_15": {
            "time": [
                1798240500,  # 2026-12-25T23:15:00Z
                1798241400,  # 2026-12-25T23:30:00Z
            ],
            "global_tilted_irradiance": [100, 200],
        },
    }
    forecast = normalize_open_meteo_pv(
        response,
        system=PVSystem(5, 35, 0, 10),
        start=datetime.fromisoformat("2026-12-25T23:00:00+00:00"),
        end=datetime.fromisoformat("2026-12-25T23:30:00+00:00"),
    )

    assert [item.pv_kwh for item in forecast] == pytest.approx([0.1125, 0.225])


@pytest.mark.asyncio
async def test_open_meteo_fetch_sends_site_parameters_and_normalizes_response(
    monkeypatch,
) -> None:
    """The HTTP adapter requests tilted UTC data and feeds the same validator."""
    start = datetime.fromisoformat("2026-12-25T23:00:00+00:00")
    end = datetime.fromisoformat("2026-12-25T23:30:00+00:00")
    response_payload = {
        "minutely_15_units": {"global_tilted_irradiance": "W/m²"},
        "minutely_15": {
            "time": [
                int((start + timedelta(minutes=15)).timestamp()),
                int(end.timestamp()),
            ],
            "global_tilted_irradiance": [100, 200],
        },
    }

    class FakeResponse:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            return None

        async def json(self):
            return response_payload

    class FakeSession:
        def get(self, url: str, *, params: dict):
            self.url = url
            self.params = params
            return FakeResponse()

    session = FakeSession()
    monkeypatch.setattr(
        "custom_components.wattomaton.pv.async_get_clientsession",
        lambda _hass: session,
    )

    forecast = await async_fetch_open_meteo_pv(
        object(),
        latitude=52.1,
        longitude=5.1,
        system=PVSystem(5, 35, 0, 10),
        start=start,
        end=end,
    )

    assert len(forecast) == 2
    assert session.url == "https://api.open-meteo.com/v1/forecast"
    assert session.params["latitude"] == 52.1
    assert session.params["longitude"] == 5.1
    assert session.params["tilt"] == 35
    assert session.params["azimuth"] == 0
    assert session.params["timeformat"] == "unixtime"
    assert session.params["timezone"] == "GMT"
