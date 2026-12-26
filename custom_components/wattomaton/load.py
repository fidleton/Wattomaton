"""Build a weekday/time household-load forecast from normalized Recorder data."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import math
from statistics import median
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homeassistant.core import HomeAssistant

from .prices import PriceDataError


QUARTER = timedelta(minutes=15)
SUPPORTED_DURATIONS = {
    timedelta(minutes=5),
    QUARTER,
    timedelta(hours=1),
}


@dataclass(frozen=True)
class LoadHistoryInterval:
    """Represent Recorder energy or mean-power data for one source interval."""

    timestamp: datetime
    duration: timedelta
    value: float
    unit: Literal["kWh", "W"]


@dataclass(frozen=True)
class LoadForecastInterval:
    """Represent median forecast consumption for one UTC quarter-hour."""

    timestamp: datetime
    load_kwh: float
    source_resolution: Literal["5-minute", "quarter-hour", "hourly", "mixed"]


async def async_fetch_recorder_load_history(
    hass: HomeAssistant,
    *,
    entity_id: str,
    horizon_start: datetime,
    timezone_name: str,
    max_history_days: int = 28,
    short_term_days: int = 10,
) -> list[LoadHistoryInterval]:
    """Read local Recorder statistics and normalize them for profile building.

    Recent 5-minute statistics are preferred, with older hours read from
    long-term statistics. Energy entities use Recorder's per-period cumulative
    change; power entities use the period mean. This function only reads the
    selected entity and does not infer that grid import is whole-house use.
    """
    entity = hass.states.get(entity_id)
    if entity is None:
        raise PriceDataError("Selected household consumption entity is unavailable")
    device_class = entity.attributes.get("device_class")
    state_class = entity.attributes.get("state_class")
    if device_class == "energy" and state_class in {"total", "total_increasing"}:
        metric: Literal["energy", "power"] = "energy"
        output_unit: Literal["kWh", "W"] = "kWh"
        statistic_types = {"change"}
    elif device_class == "power" and state_class == "measurement":
        metric = "power"
        output_unit = "W"
        statistic_types = {"mean"}
    else:
        raise PriceDataError(
            "Load source must be total household energy or measured household power"
        )
    if max_history_days < 14 or not 1 <= short_term_days < max_history_days:
        raise PriceDataError("Recorder history windows are invalid")

    start = _as_utc(horizon_start, "Load horizon start")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, TypeError, ValueError) as err:
        raise PriceDataError("Load profile timezone is invalid") from err
    anchor_date = start.astimezone(zone).date()
    history_end = _local_midnight_utc(anchor_date, zone)
    short_start = _local_midnight_utc(
        anchor_date - timedelta(days=short_term_days), zone
    )
    history_start = _local_midnight_utc(
        anchor_date - timedelta(days=max_history_days), zone
    )

    try:
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import statistics_during_period

        recorder = get_instance(hass)
        units = {entity_id: output_unit}
        long_rows = await recorder.async_add_executor_job(
            statistics_during_period,
            hass,
            history_start,
            short_start,
            {entity_id},
            "hour",
            units,
            statistic_types,
        )
        short_rows = await recorder.async_add_executor_job(
            statistics_during_period,
            hass,
            short_start,
            history_end,
            {entity_id},
            "5minute",
            units,
            statistic_types,
        )
    except (KeyError, RuntimeError) as err:
        raise PriceDataError("Home Assistant Recorder statistics are unavailable") from err

    normalized = _recorder_rows_to_intervals(
        long_rows.get(entity_id, []), metric=metric, expected_duration=timedelta(hours=1)
    )
    normalized.extend(
        _recorder_rows_to_intervals(
            short_rows.get(entity_id, []),
            metric=metric,
            expected_duration=timedelta(minutes=5),
        )
    )
    normalized.sort(key=lambda item: item.timestamp)
    return normalized


def build_load_forecast(
    history: list[LoadHistoryInterval],
    *,
    horizon_start: datetime,
    horizon_end: datetime,
    timezone_name: str,
    max_history_days: int = 28,
    min_complete_days: int = 14,
) -> list[LoadForecastInterval]:
    """Create a local weekday/quarter-hour median from complete recent days.

    Five-minute and 15-minute source energies are summed into quarters. Hourly
    data is divided evenly over four quarters and labelled accordingly. Only
    complete source days count toward the minimum; missing history is never
    interpolated or replaced with zero.
    """
    start = _as_utc(horizon_start, "Load horizon start")
    end = _as_utc(horizon_end, "Load horizon end")
    if end - start != timedelta(hours=24):
        raise PriceDataError("Load forecast horizon must be exactly 24 hours")
    if start.minute % 15 or start.second or start.microsecond:
        raise PriceDataError("Load horizon must align to quarter-hours")
    try:
        local_zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, TypeError, ValueError) as err:
        raise PriceDataError("Load profile timezone is invalid") from err
    if not history:
        raise PriceDataError("Household load history is unavailable")
    if max_history_days < min_complete_days or min_complete_days <= 0:
        raise PriceDataError("Load history day limits are invalid")

    energy_by_quarter: dict[datetime, float] = defaultdict(float)
    covered_seconds: dict[datetime, float] = defaultdict(float)
    source_intervals: list[tuple[datetime, datetime]] = []
    resolutions: set[Literal["5-minute", "quarter-hour", "hourly"]] = set()

    for index, interval in enumerate(history):
        interval_start = _as_utc(interval.timestamp, f"History interval {index}")
        if interval.duration not in SUPPORTED_DURATIONS:
            raise PriceDataError(f"History interval {index} has unsupported duration")
        if not _finite(interval.value) or interval.value < 0:
            raise PriceDataError(f"History interval {index} has invalid consumption")
        if interval.unit not in {"kWh", "W"}:
            raise PriceDataError(f"History interval {index} has unsupported units")
        if interval_start.second or interval_start.microsecond:
            raise PriceDataError(f"History interval {index} is not time-aligned")
        if interval.duration == timedelta(hours=1):
            if interval_start.minute:
                raise PriceDataError(f"Hourly interval {index} must start on the hour")
            resolutions.add("hourly")
        elif interval.duration == QUARTER:
            if interval_start.minute % 15:
                raise PriceDataError(f"Quarter-hour interval {index} is misaligned")
            resolutions.add("quarter-hour")
        else:
            if interval_start.minute % 5:
                raise PriceDataError(f"Five-minute interval {index} is misaligned")
            resolutions.add("5-minute")

        interval_end = interval_start + interval.duration
        source_intervals.append((interval_start, interval_end))
        energy_kwh = (
            float(interval.value)
            if interval.unit == "kWh"
            else float(interval.value) * interval.duration.total_seconds() / 3_600_000
        )
        slot = _floor_to_quarter(interval_start)
        while slot < interval_end:
            overlap_start = max(slot, interval_start)
            overlap_end = min(slot + QUARTER, interval_end)
            overlap_seconds = (overlap_end - overlap_start).total_seconds()
            if overlap_seconds > 0:
                energy_by_quarter[slot] += energy_kwh * (
                    overlap_seconds / interval.duration.total_seconds()
                )
                covered_seconds[slot] += overlap_seconds
            slot += QUARTER

    source_intervals.sort()
    for previous, current in zip(source_intervals, source_intervals[1:]):
        if current[0] < previous[1]:
            raise PriceDataError("Household history has overlapping intervals")

    anchor_date = start.astimezone(local_zone).date()
    first_date = anchor_date - timedelta(days=max_history_days)
    history_days: dict[date, list[tuple[tuple[int, int, int], float]]] = defaultdict(list)
    slot = _local_midnight_utc(first_date, local_zone)
    history_end = _local_midnight_utc(anchor_date, local_zone)
    while slot < history_end:
        next_slot = slot + QUARTER
        if covered_seconds.get(slot, 0) == QUARTER.total_seconds():
            local = slot.astimezone(local_zone)
            local_key = (local.hour, local.minute, local.fold)
            history_days[local.date()].append((local_key, energy_by_quarter[slot]))
        slot = next_slot

    complete_days: list[date] = []
    current_date = first_date
    while current_date < anchor_date:
        day_start = _local_midnight_utc(current_date, local_zone)
        day_end = _local_midnight_utc(current_date + timedelta(days=1), local_zone)
        expected_count = int((day_end - day_start) / QUARTER)
        observed = history_days.get(current_date, [])
        # Compare wall-time key multiplicity so both fall-back quarters remain
        # distinct UTC records while skipped spring-forward times stay absent.
        expected_keys = Counter(
            _local_slot_key(day_start + QUARTER * index, local_zone)
            for index in range(expected_count)
        )
        if len(observed) == expected_count and Counter(key for key, _ in observed) == expected_keys:
            complete_days.append(current_date)
        current_date += timedelta(days=1)

    if len(complete_days) < min_complete_days:
        raise PriceDataError(
            f"Household load history has {len(complete_days)} complete days; "
            f"{min_complete_days} are required"
        )

    profile: dict[tuple[int, int, int], list[float]] = defaultdict(list)
    for day in complete_days:
        day_start = _local_midnight_utc(day, local_zone)
        observed = history_days[day]
        daily_slots: dict[tuple[int, int], list[float]] = defaultdict(list)
        for (hour, minute, _fold), energy in observed:
            daily_slots[(hour, minute)].append(energy)
        for (hour, minute), values in daily_slots.items():
            profile[(day.weekday(), hour, minute)].append(sum(values) / len(values))

    source_resolution: Literal["5-minute", "quarter-hour", "hourly", "mixed"] = (
        next(iter(resolutions)) if len(resolutions) == 1 else "mixed"
    )
    forecast: list[LoadForecastInterval] = []
    slot = start
    while slot < end:
        local = slot.astimezone(local_zone)
        key = (local.weekday(), local.hour, local.minute)
        samples = profile.get(key)
        if not samples:
            raise PriceDataError(
                f"Household history has no matching weekday/time slot for {slot.isoformat()}"
            )
        forecast.append(
            LoadForecastInterval(slot, median(samples), source_resolution)
        )
        slot += QUARTER
    return forecast


def _finite(value: Any) -> bool:
    """Reject booleans and non-finite numeric history values."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _as_utc(value: datetime, label: str) -> datetime:
    """Require aware timestamps and canonicalize them to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise PriceDataError(f"{label} timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def _floor_to_quarter(value: datetime) -> datetime:
    """Return the UTC quarter-hour containing the given source timestamp."""
    minute = value.minute - value.minute % 15
    return value.replace(minute=minute, second=0, microsecond=0)


def _local_midnight_utc(day: date, zone: ZoneInfo) -> datetime:
    """Convert local midnight to UTC for DST-safe calendar-day boundaries."""
    return datetime.combine(day, datetime.min.time(), zone).astimezone(timezone.utc)


def _local_slot_key(value: datetime, zone: ZoneInfo) -> tuple[int, int, int]:
    """Keep repeated DST wall times distinct while validating complete days."""
    local = value.astimezone(zone)
    return (local.hour, local.minute, local.fold)


def _recorder_rows_to_intervals(
    rows: Sequence[Mapping[str, Any]],
    *,
    metric: Literal["energy", "power"],
    expected_duration: timedelta,
) -> list[LoadHistoryInterval]:
    """Convert HA Recorder period rows to explicit energy or mean-power inputs."""
    normalized: list[LoadHistoryInterval] = []
    value_key = "change" if metric == "energy" else "mean"
    unit: Literal["kWh", "W"] = "kWh" if metric == "energy" else "W"
    for row in rows:
        value = row.get(value_key)
        if value is None:
            continue
        if not _finite(value) or value < 0:
            raise PriceDataError("Recorder history contains invalid consumption")
        try:
            timestamp = datetime.fromtimestamp(row["start"], timezone.utc)
            duration = timedelta(seconds=row["end"] - row["start"])
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as err:
            raise PriceDataError("Recorder statistics row is malformed") from err
        if duration != expected_duration:
            raise PriceDataError("Recorder returned an unexpected statistic interval")
        normalized.append(LoadHistoryInterval(timestamp, duration, float(value), unit))
    return normalized
