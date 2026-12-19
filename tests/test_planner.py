"""Behavior contract for profitable two-interval battery arbitrage."""

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.wattomaton.models import IntervalRecord


@pytest.mark.parametrize(
    (
        "high_interval_load_kwh",
        "high_interval_export_price_per_kwh",
        "expected_high_interval_grid_export_kw",
        "expected_profit",
    ),
    [
        pytest.param(0.0, 0.40, 1.0, 0.30, id="export-to-grid"),
        pytest.param(1.0, 0.08, 0.0, 0.40, id="cover-household-load"),
    ],
)
def test_cheap_charge_is_used_in_the_high_value_interval(
    high_interval_load_kwh,
    high_interval_export_price_per_kwh,
    expected_high_interval_grid_export_kw,
    expected_profit,
):
    """Cheap grid energy is later exported or used to avoid an expensive import."""
    from custom_components.wattomaton.planner import plan_intervals

    intervals = [
        IntervalRecord(
            timestamp=datetime(2026, 12, 19, 12, tzinfo=timezone.utc),
            duration=timedelta(hours=1),
            import_price_per_kwh=0.10,
            export_price_per_kwh=0.08,
            currency="EUR",
            load_kwh=0.0,
            pv_kwh=0.0,
        ),
        IntervalRecord(
            timestamp=datetime(2026, 12, 19, 13, tzinfo=timezone.utc),
            duration=timedelta(hours=1),
            import_price_per_kwh=0.50,
            export_price_per_kwh=high_interval_export_price_per_kwh,
            currency="EUR",
            load_kwh=high_interval_load_kwh,
            pv_kwh=0.0,
        ),
    ]

    plan = plan_intervals(
        intervals=intervals,
        initial_soc_kwh=0.0,
        capacity_kwh=1.0,
        max_charge_power_kw=1.0,
        max_discharge_power_kw=1.0,
        charge_efficiency=1.0,
        discharge_efficiency=1.0,
        target_soc_kwh=0.0,
    )

    assert [step.charge_power_kw for step in plan.steps] == pytest.approx([1.0, 0.0])
    assert [step.discharge_power_kw for step in plan.steps] == pytest.approx([0.0, 1.0])
    assert [step.grid_import_power_kw for step in plan.steps] == pytest.approx([1.0, 0.0])
    assert [step.grid_export_power_kw for step in plan.steps] == pytest.approx(
        [0.0, expected_high_interval_grid_export_kw]
    )
    assert plan.expected_profit == pytest.approx(expected_profit)
