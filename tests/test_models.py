"""Tests for the explicit-unit planning input records."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.wattomaton.models import IntervalRecord


def test_interval_record_exposes_aligned_values_with_explicit_units():
    """The record keeps every input tied to one timestamp and interval."""
    interval = IntervalRecord(
        timestamp=datetime(2026, 12, 19, 12, tzinfo=timezone.utc),
        duration=timedelta(minutes=30),
        import_price_per_kwh=0.24,
        export_price_per_kwh=0.08,
        currency="EUR",
        load_kwh=0.7,
        pv_kwh=0.4,
    )

    assert interval.timestamp == datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
    assert interval.duration == timedelta(minutes=30)
    assert interval.import_price_per_kwh == 0.24
    assert interval.export_price_per_kwh == 0.08
    assert interval.currency == "EUR"
    assert interval.load_kwh == 0.7
    assert interval.pv_kwh == 0.4


def test_interval_record_rejects_unitless_field_names():
    """Generic names cannot silently obscure the units of numeric inputs."""
    with pytest.raises(TypeError):
        IntervalRecord(
            timestamp=datetime(2026, 12, 19, 12, tzinfo=timezone.utc),
            duration=30,
            import_price=0.24,
            export_price=0.08,
            load=0.7,
            pv=0.4,
        )
