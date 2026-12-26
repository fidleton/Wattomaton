"""Normalize Nord Pool action prices and household tariff adjustments.

This module is deliberately independent of Home Assistant and the battery
adapter. It turns the action's currency/MWh intervals into complete UTC
quarter-hour prices before any planner or dispatch code can consume them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Mapping


QUARTER_HOUR = timedelta(minutes=15)
HOUR = timedelta(hours=1)


class PriceDataError(ValueError):
    """Raised when market data cannot safely cover the requested horizon."""


@dataclass(frozen=True)
class DirectionalTariff:
    """Variable charges for one direction, in the selected market currency."""

    energy_tax_per_kwh: float
    vat_percent: float
    handling_fee_per_kwh: float

    def __post_init__(self) -> None:
        """Reject non-finite charges and VAT outside the documented range."""
        values = (
            self.energy_tax_per_kwh,
            self.vat_percent,
            self.handling_fee_per_kwh,
        )
        if not all(_is_finite_number(value) for value in values):
            raise PriceDataError("Tariff adjustments must be finite numbers")
        if not 0 <= self.vat_percent <= 100:
            raise PriceDataError("VAT must be between 0 and 100 percent")

    def effective_price(self, spot_price_per_kwh: float) -> float:
        """Apply this direction's tax and fee before applying VAT."""
        if not _is_finite_number(spot_price_per_kwh):
            raise PriceDataError("Spot price must be a finite number")
        return (
            spot_price_per_kwh
            + self.energy_tax_per_kwh
            + self.handling_fee_per_kwh
        ) * (1 + self.vat_percent / 100)


@dataclass(frozen=True)
class TariffAdjustments:
    """Keep import and export settings distinct, including explicit zeroes."""

    import_tariff: DirectionalTariff
    export_tariff: DirectionalTariff


@dataclass(frozen=True)
class MarketPrice:
    """One UTC quarter-hour with normalized spot and effective prices."""

    timestamp: datetime
    currency: str
    spot_price_per_kwh: float
    import_price_per_kwh: float
    export_price_per_kwh: float


def normalize_nordpool_response(
    response: Mapping[str, Any],
    *,
    area: str,
    currency: str,
    start: datetime,
    end: datetime,
    tariffs: TariffAdjustments,
) -> list[MarketPrice]:
    """Validate and expand an area-keyed Nord Pool response to 15-minute slots.

    Hourly intervals are repeated four times; quarter-hour intervals are kept
    as supplied. Exact horizon coverage is required so a missing market slot
    cannot silently become a zero price or an incomplete dispatch plan.
    """
    if not isinstance(response, Mapping) or area not in response:
        raise PriceDataError(f"Nord Pool response is missing area {area!r}")
    if (
        not isinstance(currency, str)
        or len(currency) != 3
        or not currency.isascii()
        or not currency.isalpha()
    ):
        raise PriceDataError("Currency must be a three-letter ISO 4217 code")

    horizon_start = _require_utc(start, "horizon start")
    horizon_end = _require_utc(end, "horizon end")
    if horizon_start >= horizon_end:
        raise PriceDataError("Price horizon must have positive duration")
    if horizon_start.minute % 15 or horizon_start.second or horizon_start.microsecond:
        raise PriceDataError("Horizon start must align to a quarter-hour")
    if horizon_end.minute % 15 or horizon_end.second or horizon_end.microsecond:
        raise PriceDataError("Horizon end must align to a quarter-hour")

    source_intervals = response[area]
    if not isinstance(source_intervals, list):
        raise PriceDataError("Nord Pool area response must be a list")

    slots: dict[datetime, float] = {}
    source_slots: set[datetime] = set()
    for index, item in enumerate(source_intervals):
        if not isinstance(item, Mapping):
            raise PriceDataError(f"Price interval {index} must be an object")
        try:
            interval_start = _require_utc(_parse_datetime(item["start"]), "start")
            interval_end = _require_utc(_parse_datetime(item["end"]), "end")
            price_per_mwh = item["price"]
        except (KeyError, TypeError, ValueError) as err:
            raise PriceDataError(f"Malformed price interval {index}") from err
        if not _is_finite_number(price_per_mwh):
            raise PriceDataError(f"Price interval {index} has an invalid price")
        duration = interval_end - interval_start
        if duration not in (QUARTER_HOUR, HOUR):
            raise PriceDataError(f"Price interval {index} has unsupported duration")
        if interval_start.minute % 15 or interval_start.second or interval_start.microsecond:
            raise PriceDataError(f"Price interval {index} is not quarter-hour aligned")
        if duration == HOUR and interval_start.minute != 0:
            raise PriceDataError(f"Hourly price interval {index} is not hour aligned")

        # Nord Pool reports currency/MWh; all downstream prices use currency/kWh.
        spot_price = float(price_per_mwh) / 1000
        slot = interval_start
        while slot < interval_end:
            if slot in source_slots:
                raise PriceDataError(f"Overlapping price interval at {slot.isoformat()}")
            source_slots.add(slot)
            if horizon_start <= slot < horizon_end:
                slots[slot] = spot_price
            slot += QUARTER_HOUR

    expected = []
    slot = horizon_start
    while slot < horizon_end:
        expected.append(slot)
        slot += QUARTER_HOUR
    missing = [timestamp for timestamp in expected if timestamp not in slots]
    if missing:
        raise PriceDataError(f"Nord Pool price coverage is missing {missing[0].isoformat()}")

    return [
        MarketPrice(
            timestamp=timestamp,
            currency=currency.upper(),
            spot_price_per_kwh=slots[timestamp],
            import_price_per_kwh=tariffs.import_tariff.effective_price(slots[timestamp]),
            export_price_per_kwh=tariffs.export_tariff.effective_price(slots[timestamp]),
        )
        for timestamp in expected
    ]


def _is_finite_number(value: Any) -> bool:
    """Treat booleans as invalid even though Python considers them integers."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _parse_datetime(value: Any) -> datetime:
    """Parse Home Assistant action timestamps without accepting naive values."""
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise TypeError("Timestamp must be an ISO string or datetime")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _require_utc(value: datetime, field: str) -> datetime:
    """Require explicitly UTC timestamps, as defined by the data contract."""
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise PriceDataError(f"{field} timestamp must be timezone-aware UTC")
    return value.astimezone(timezone.utc)
