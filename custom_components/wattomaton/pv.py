"""Convert Open-Meteo tilted irradiance into normalized PV interval energy."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Literal, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import ClientError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .prices import PriceDataError


@dataclass(frozen=True)
class PVSystem:
    """User-provided assumptions needed to turn irradiance into PV energy."""

    capacity_kwp: float
    panel_tilt_degrees: float
    panel_azimuth_degrees: float
    system_losses_percent: float

    def __post_init__(self) -> None:
        """Reject absent or out-of-range system assumptions at configuration."""
        if not _finite(self.capacity_kwp) or self.capacity_kwp <= 0:
            raise PriceDataError("PV capacity must be a finite positive kWp value")
        if not _finite(self.panel_tilt_degrees) or not 0 <= self.panel_tilt_degrees <= 90:
            raise PriceDataError("PV panel tilt must be between 0 and 90 degrees")
        if not _finite(self.panel_azimuth_degrees) or not -180 <= self.panel_azimuth_degrees <= 180:
            raise PriceDataError("PV panel azimuth must be between -180 and 180 degrees")
        if not _finite(self.system_losses_percent) or not 0 <= self.system_losses_percent <= 100:
            raise PriceDataError("PV system losses must be between 0 and 100 percent")


@dataclass(frozen=True)
class PVForecastInterval:
    """Represent estimated PV energy for one normalized 15-minute interval."""

    timestamp: datetime
    pv_kwh: float
    source_resolution: Literal["15-minute", "hourly"]


async def async_fetch_open_meteo_pv(
    hass: HomeAssistant,
    *,
    latitude: float,
    longitude: float,
    system: PVSystem,
    start: datetime,
    end: datetime,
) -> list[PVForecastInterval]:
    """Fetch tilted irradiance from Open-Meteo and normalize the response.

    Configured coordinates and panel geometry are sent to Open-Meteo for a
    site-specific forecast. Unix timestamps avoid ambiguous or missing local
    wall times around daylight-saving transitions.
    """
    if not _finite(latitude) or not -90 <= latitude <= 90:
        raise PriceDataError("PV latitude must be between -90 and 90 degrees")
    if not _finite(longitude) or not -180 <= longitude <= 180:
        raise PriceDataError("PV longitude must be between -180 and 180 degrees")
    horizon_start = _require_utc(start, "PV horizon start")
    horizon_end = _require_utc(end, "PV horizon end")
    if horizon_end <= horizon_start:
        raise PriceDataError("PV forecast horizon must have positive duration")
    if horizon_end - horizon_start > timedelta(days=2):
        raise PriceDataError("Open-Meteo request horizon cannot exceed two days")

    parameters = {
        "latitude": float(latitude),
        "longitude": float(longitude),
        "hourly": "global_tilted_irradiance",
        "minutely_15": "global_tilted_irradiance",
        "tilt": system.panel_tilt_degrees,
        "azimuth": system.panel_azimuth_degrees,
        "timezone": "GMT",
        "timeformat": "unixtime",
        "forecast_days": 2,
    }
    session = async_get_clientsession(hass)
    try:
        async with session.get(
            "https://api.open-meteo.com/v1/forecast", params=parameters
        ) as response:
            response.raise_for_status()
            payload = await response.json()
    except (ClientError, TimeoutError, ValueError) as err:
        raise PriceDataError("Open-Meteo PV forecast request failed") from err
    if not isinstance(payload, Mapping):
        raise PriceDataError("Open-Meteo returned a malformed forecast")
    return normalize_open_meteo_pv(
        payload, system=system, start=horizon_start, end=horizon_end
    )


def normalize_open_meteo_pv(
    response: Mapping[str, Any],
    *,
    system: PVSystem,
    start: datetime,
    end: datetime,
) -> list[PVForecastInterval]:
    """Convert UTC tilted-irradiance intervals into fully covered PV energy.

    Open-Meteo's irradiance timestamp marks the end of its preceding interval.
    Prefer 15-minute data when present; hourly energy is divided equally among
    four slots and remains labelled hourly-resolution for downstream display.
    Horizontal radiation is never substituted for missing tilted irradiance.
    """
    horizon_start = _require_utc(start, "PV horizon start")
    horizon_end = _require_utc(end, "PV horizon end")
    if horizon_start >= horizon_end:
        raise PriceDataError("PV forecast horizon must have positive duration")
    if horizon_start.minute % 15 or horizon_start.second or horizon_start.microsecond:
        raise PriceDataError("PV horizon start must align to a quarter-hour")
    if horizon_end.minute % 15 or horizon_end.second or horizon_end.microsecond:
        raise PriceDataError("PV horizon end must align to a quarter-hour")

    if isinstance(response.get("minutely_15"), Mapping):
        source_name = "minutely_15"
        duration = timedelta(minutes=15)
        resolution: Literal["15-minute", "hourly"] = "15-minute"
    elif "hourly" in response:
        source_name = "hourly"
        duration = timedelta(hours=1)
        resolution = "hourly"
    else:
        raise PriceDataError("Open-Meteo response has no tilted-irradiance forecast")

    source = response[source_name]
    units = response.get(f"{source_name}_units", {})
    if not isinstance(source, Mapping) or not isinstance(units, Mapping):
        raise PriceDataError("Open-Meteo irradiance data is malformed")
    if units.get("global_tilted_irradiance") not in {"W/m²", "W/m2"}:
        raise PriceDataError("Open-Meteo tilted irradiance must use W/m²")
    times = source.get("time")
    irradiance_values = source.get("global_tilted_irradiance")
    if (
        not isinstance(times, list)
        or not isinstance(irradiance_values, list)
        or len(times) != len(irradiance_values)
    ):
        raise PriceDataError("Open-Meteo irradiance timestamps and values must align")

    source_slots: set[datetime] = set()
    forecast_slots: dict[datetime, float] = {}
    for index, (raw_time, irradiance) in enumerate(zip(times, irradiance_values)):
        interval_end = _parse_open_meteo_time(raw_time, response.get("timezone"))
        interval_start = interval_end - duration
        if interval_end in source_slots:
            raise PriceDataError(f"Duplicate Open-Meteo time at {interval_end.isoformat()}")
        source_slots.add(interval_end)
        if not _finite(irradiance) or irradiance < 0:
            raise PriceDataError(f"Open-Meteo irradiance value {index} is invalid")
        if duration == timedelta(hours=1) and (
            interval_end.minute != 0 or interval_end.second or interval_end.microsecond
        ):
            raise PriceDataError("Hourly Open-Meteo times must align to the hour")
        if interval_end.minute % 15 or interval_end.second or interval_end.microsecond:
            raise PriceDataError("Open-Meteo time must align to a quarter-hour")

        energy_kwh = (
            float(irradiance)
            * duration.total_seconds()
            / 3600
            * system.capacity_kwp
            / 1000
            * (1 - system.system_losses_percent / 100)
        )
        slot = interval_start
        while slot < interval_end:
            if horizon_start <= slot < horizon_end:
                if slot in forecast_slots:
                    raise PriceDataError(f"Overlapping Open-Meteo interval at {slot.isoformat()}")
                forecast_slots[slot] = energy_kwh / (4 if resolution == "hourly" else 1)
            slot += timedelta(minutes=15)

    expected: list[datetime] = []
    slot = horizon_start
    while slot < horizon_end:
        expected.append(slot)
        slot += timedelta(minutes=15)
    missing = [timestamp for timestamp in expected if timestamp not in forecast_slots]
    if missing:
        raise PriceDataError(f"PV forecast is missing {missing[0].isoformat()}")
    return [
        PVForecastInterval(timestamp, forecast_slots[timestamp], resolution)
        for timestamp in expected
    ]


def _finite(value: Any) -> bool:
    """Treat booleans as invalid even though they are integer subclasses."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _parse_open_meteo_time(value: Any, timezone_name: Any) -> datetime:
    """Interpret Open-Meteo's timezone-local wall time as UTC only when UTC."""
    if isinstance(value, bool):
        raise PriceDataError("Open-Meteo Unix timestamp is invalid")
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise PriceDataError("Open-Meteo Unix timestamp is invalid")
        try:
            return datetime.fromtimestamp(value, timezone.utc)
        except (OverflowError, OSError, ValueError) as err:
            raise PriceDataError("Open-Meteo Unix timestamp is out of range") from err
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as err:
            raise PriceDataError("Open-Meteo timestamp is malformed") from err
    else:
        raise PriceDataError("Open-Meteo timestamp must be an ISO string")

    if parsed.tzinfo is not None:
        return _require_utc(parsed, "Open-Meteo")
    if not isinstance(timezone_name, str):
        raise PriceDataError("Open-Meteo timezone is missing")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as err:
        raise PriceDataError("Open-Meteo timezone is invalid") from err
    if parsed.replace(tzinfo=zone).utcoffset() != timedelta(0):
        raise PriceDataError("Request Open-Meteo timestamps in UTC/GMT")
    return parsed.replace(tzinfo=zone).astimezone(timezone.utc)


def _require_utc(value: datetime, field: str) -> datetime:
    """Require explicitly UTC timestamps and return the canonical UTC value."""
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise PriceDataError(f"{field} timestamp must be timezone-aware UTC")
    return value.astimezone(timezone.utc)
