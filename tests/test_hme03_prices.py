"""Regression tests for the first HME-03 price normalization slice."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from custom_components.wattomaton.prices import (
    DirectionalTariff,
    PriceDataError,
    TariffAdjustments,
    normalize_nordpool_response,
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
