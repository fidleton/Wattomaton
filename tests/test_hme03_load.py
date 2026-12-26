"""Regression tests for the HME-03 historical household-load profile."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from custom_components.wattomaton.load import (
    LoadHistoryInterval,
    _recorder_rows_to_intervals,
    async_fetch_recorder_load_history,
    build_load_forecast,
)
from custom_components.wattomaton.prices import PriceDataError


def _quarter_hour_history(days: int = 14) -> list[LoadHistoryInterval]:
    """Create complete quarter-hour total-consumption history in UTC."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        LoadHistoryInterval(
            timestamp=start + timedelta(days=day, minutes=15 * slot),
            duration=timedelta(minutes=15),
            value=0.1,
            unit="kWh",
        )
        for day in range(days)
        for slot in range(96)
    ]


def test_quarter_hour_history_builds_weekday_time_median() -> None:
    """Fourteen complete days produce 96 matching local quarter-hour slots."""
    forecast = build_load_forecast(
        _quarter_hour_history(),
        horizon_start=datetime(2026, 1, 15, tzinfo=timezone.utc),
        horizon_end=datetime(2026, 1, 16, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert len(forecast) == 96
    assert all(item.load_kwh == pytest.approx(0.1) for item in forecast)
    assert {item.source_resolution for item in forecast} == {"quarter-hour"}


def test_hourly_history_is_evenly_divided_and_marked_hourly() -> None:
    """Hourly kWh source values are distributed across four forecast slots."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    history = [
        LoadHistoryInterval(
            timestamp=start + timedelta(days=day, hours=hour),
            duration=timedelta(hours=1),
            value=0.4,
            unit="kWh",
        )
        for day in range(14)
        for hour in range(24)
    ]

    forecast = build_load_forecast(
        history,
        horizon_start=datetime(2026, 1, 15, tzinfo=timezone.utc),
        horizon_end=datetime(2026, 1, 16, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert len(forecast) == 96
    assert all(item.load_kwh == pytest.approx(0.1) for item in forecast)
    assert {item.source_resolution for item in forecast} == {"hourly"}


def test_five_minute_mean_power_is_integrated_and_aggregated() -> None:
    """Recorder mean watts become energy before three samples form a quarter."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    history = [
        LoadHistoryInterval(
            timestamp=start + timedelta(days=day, minutes=5 * sample),
            duration=timedelta(minutes=5),
            value=240,
            unit="W",
        )
        for day in range(14)
        for sample in range(288)
    ]

    forecast = build_load_forecast(
        history,
        horizon_start=datetime(2026, 1, 15, tzinfo=timezone.utc),
        horizon_end=datetime(2026, 1, 16, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert all(item.load_kwh == pytest.approx(0.06) for item in forecast)
    assert {item.source_resolution for item in forecast} == {"5-minute"}


def test_local_day_completeness_handles_spring_dst_short_day() -> None:
    """A 23-hour local day counts as complete with 92 UTC quarter slots."""
    zone = ZoneInfo("Europe/Amsterdam")
    history: list[LoadHistoryInterval] = []
    first_day = date(2026, 3, 16)
    for day_offset in range(14):
        day = first_day + timedelta(days=day_offset)
        local_start = datetime.combine(day, datetime.min.time(), zone)
        local_end = datetime.combine(day + timedelta(days=1), datetime.min.time(), zone)
        utc_start = local_start.astimezone(timezone.utc)
        count = int((local_end.astimezone(timezone.utc) - utc_start) / timedelta(minutes=15))
        history.extend(
            LoadHistoryInterval(
                timestamp=utc_start + timedelta(minutes=15 * slot),
                duration=timedelta(minutes=15),
                value=0.1,
                unit="kWh",
            )
            for slot in range(count)
        )

    forecast = build_load_forecast(
        history,
        horizon_start=datetime(2026, 3, 30, tzinfo=timezone.utc),
        horizon_end=datetime(2026, 3, 31, tzinfo=timezone.utc),
        timezone_name="Europe/Amsterdam",
    )

    assert len(forecast) == 96
    assert all(item.load_kwh == pytest.approx(0.1) for item in forecast)


def test_incomplete_or_overlapping_history_is_rejected() -> None:
    """Only 14 complete days qualify; duplicate source intervals are invalid."""
    with pytest.raises(PriceDataError, match="13 complete days"):
        build_load_forecast(
            _quarter_hour_history(13),
            horizon_start=datetime(2026, 1, 15, tzinfo=timezone.utc),
            horizon_end=datetime(2026, 1, 16, tzinfo=timezone.utc),
            timezone_name="UTC",
        )


def test_recorder_rows_use_mean_for_power_and_change_for_energy() -> None:
    """Recorder sums are consumed as interval deltas rather than raw totals."""
    rows = [
        {"start": 1_798_243_200, "end": 1_798_246_800, "change": 0.25},
    ]
    normalized = _recorder_rows_to_intervals(
        rows, metric="energy", expected_duration=timedelta(hours=1)
    )

    assert len(normalized) == 1
    assert normalized[0].value == 0.25
    assert normalized[0].unit == "kWh"
    with pytest.raises(PriceDataError, match="invalid consumption"):
        _recorder_rows_to_intervals(
            [{"start": 0, "end": 3600, "change": -1}],
            metric="energy",
            expected_duration=timedelta(hours=1),
        )


@pytest.mark.asyncio
async def test_recorder_adapter_prefers_recent_five_minute_statistics(monkeypatch) -> None:
    """The adapter reads older hourly rows and recent five-minute rows locally."""
    calls: list[str] = []

    class FakeRecorder:
        async def async_add_executor_job(self, target, *args):
            return target(*args)

    entity = SimpleNamespace(
        attributes={"device_class": "power", "state_class": "measurement"}
    )
    hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda entity_id: entity),
    )

    def fake_statistics(
        _hass, start_time, _end_time, _ids, period, _units, _types
    ):
        calls.append(period)
        seconds = 3600 if period == "hour" else 300
        start_ts = start_time.timestamp()
        return {
            "sensor.whole_home_power": [
                {"start": start_ts, "end": start_ts + seconds, "mean": 500}
            ]
        }

    monkeypatch.setattr(
        "homeassistant.components.recorder.get_instance",
        lambda _hass: FakeRecorder(),
    )
    monkeypatch.setattr(
        "homeassistant.components.recorder.statistics.statistics_during_period",
        fake_statistics,
    )

    result = await async_fetch_recorder_load_history(
        hass,
        entity_id="sensor.whole_home_power",
        horizon_start=datetime(2026, 12, 26, tzinfo=timezone.utc),
        timezone_name="Europe/Amsterdam",
    )

    assert calls == ["hour", "5minute"]
    assert [item.duration for item in result] == [
        timedelta(hours=1),
        timedelta(minutes=5),
    ]
    assert all(item.unit == "W" and item.value == 500 for item in result)

    history = _quarter_hour_history()
    with pytest.raises(PriceDataError, match="overlapping"):
        build_load_forecast(
            history + [history[0]],
            horizon_start=datetime(2026, 1, 15, tzinfo=timezone.utc),
            horizon_end=datetime(2026, 1, 16, tzinfo=timezone.utc),
            timezone_name="UTC",
        )
