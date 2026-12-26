"""Regression tests for passive HomeWizard battery-phase inference."""

from datetime import datetime, timedelta, timezone

from custom_components.wattomaton.phase import PassivePhaseDetector, PhaseObservation


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def _sample(
    index: int,
    battery_w: float,
    phase_power: dict[str, float],
    *,
    stale: bool = False,
) -> PhaseObservation:
    """Build an aligned three-phase observation for one timestamp."""
    timestamp = NOW - timedelta(seconds=25 - index * 5)
    if stale:
        timestamp = NOW - timedelta(seconds=31)
    return PhaseObservation(
        battery_timestamp=timestamp,
        battery_power_w=battery_w,
        phase_power_w=phase_power,
        phase_timestamps={phase: timestamp for phase in ("L1", "L2", "L3")},
    )


def _five_l2_events() -> list[PhaseObservation]:
    """Return five significant alternating charge/discharge responses on L2."""
    samples = [_sample(0, 0, {"L1": 1000, "L2": 1000, "L3": 1000})]
    battery_values = [300, -300, 300, -300, 300]
    l2_values = [700, 1300, 700, 1300, 700]
    for index, (battery_w, l2_w) in enumerate(zip(battery_values, l2_values), 1):
        samples.append(
            _sample(index, battery_w, {"L1": 1000, "L2": l2_w, "L3": 1000})
        )
    return samples


def test_detector_requires_five_mixed_direction_events_and_detects_l2() -> None:
    """Five aligned inverse responses in both battery modes detect one phase."""
    detector = PassivePhaseDetector()

    results = [detector.observe(sample, now=NOW) for sample in _five_l2_events()]

    assert results[:5] == [None] * 5
    assert results[-1] == "L2"


def test_detector_keeps_phase_unknown_when_runner_up_is_too_close() -> None:
    """A 4-to-3 score does not meet the two-times runner-up requirement."""
    detector = PassivePhaseDetector()
    samples = [_sample(0, 0, {"L1": 1000, "L2": 1000, "L3": 1000})]
    battery_values = [300, -300, 300, -300, 300]
    # L2 qualifies on the first four events; L1 qualifies on the first three.
    l1_values = [700, 1300, 700, 700, 700]
    l2_values = [700, 1300, 700, 1300, 1000]
    for index, (battery_w, l1_w, l2_w) in enumerate(
        zip(battery_values, l1_values, l2_values), 1
    ):
        samples.append(
            _sample(index, battery_w, {"L1": l1_w, "L2": l2_w, "L3": 1000})
        )

    for sample in samples:
        result = detector.observe(sample, now=NOW)

    assert result is None


def test_stale_observation_invalidates_detected_mapping() -> None:
    """A stale P1/battery sample drops the mapping and resets evidence."""
    detector = PassivePhaseDetector()
    for sample in _five_l2_events():
        detector.observe(sample, now=NOW)
    assert detector.phase == "L2"

    result = detector.observe(
        _sample(6, -300, {"L1": 1000, "L2": 1300, "L3": 1000}, stale=True),
        now=NOW,
    )

    assert result is None
    assert detector.phase is None


def test_contradictory_response_invalidates_phase_mapping() -> None:
    """A new phase response invalidates L2 when L2 itself does not respond."""
    detector = PassivePhaseDetector()
    samples = _five_l2_events()
    for sample in samples:
        detector.observe(sample, now=NOW)
    assert detector.phase == "L2"

    baseline = samples[-1]
    moved = PhaseObservation(
        battery_timestamp=NOW,
        battery_power_w=-300,
        phase_power_w={
            "L1": baseline.phase_power_w["L1"] + 600,
            "L2": baseline.phase_power_w["L2"],
            "L3": baseline.phase_power_w["L3"],
        },
        phase_timestamps={phase: NOW for phase in ("L1", "L2", "L3")},
    )

    assert detector.observe(moved, now=NOW) is None
    assert detector.phase is None
