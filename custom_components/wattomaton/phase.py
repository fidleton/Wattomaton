"""Passive battery phase inference from aligned battery and P1 power samples."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from typing import Literal, Mapping


Phase = Literal["L1", "L2", "L3"]
PHASES: tuple[Phase, ...] = ("L1", "L2", "L3")
PAIR_SKEW = timedelta(seconds=10)
MAX_AGE = timedelta(seconds=30)
SIGNIFICANT_CHANGE_W = 100.0
MIN_RESPONSE_FRACTION = 0.5


class PhaseInputError(ValueError):
    """Raised when battery/P1 samples are incomplete or not safely aligned."""


@dataclass(frozen=True)
class PhaseObservation:
    """Represent one normalized, timestamped battery and three-phase sample."""

    battery_timestamp: datetime
    battery_power_w: float
    phase_power_w: Mapping[Phase, float]
    phase_timestamps: Mapping[Phase, datetime]

    def validate(self, *, now: datetime) -> None:
        """Require fresh UTC readings paired within the contract's skew limit."""
        now_utc = _as_utc(now, "current time")
        battery_time = _as_utc(self.battery_timestamp, "battery")
        if not _finite(self.battery_power_w):
            raise PhaseInputError("Battery power must be a finite number in watts")
        if set(self.phase_power_w) != set(PHASES) or set(self.phase_timestamps) != set(
            PHASES
        ):
            raise PhaseInputError("All L1/L2/L3 power readings are required")
        _require_fresh(battery_time, now_utc, "Battery")
        for phase in PHASES:
            power = self.phase_power_w[phase]
            if not _finite(power):
                raise PhaseInputError(f"{phase} power must be a finite number in watts")
            phase_time = _as_utc(self.phase_timestamps[phase], phase)
            _require_fresh(phase_time, now_utc, phase)
            if abs(phase_time - battery_time) > PAIR_SKEW:
                raise PhaseInputError(f"{phase} and battery readings are not aligned")


@dataclass(frozen=True)
class _Event:
    """Summarize one significant battery-power change and its phase responses."""

    mode: Literal["charge", "discharge"]
    qualifying_phases: frozenset[Phase]


class PassivePhaseDetector:
    """Infer a phase only from repeated, unambiguous passive observations.

    This detector never commands battery power. It watches natural AC power
    changes, scores inverse P1 responses, and drops a stored mapping as soon as
    a contradictory response points to another phase.
    """

    def __init__(self) -> None:
        self._previous: PhaseObservation | None = None
        self._events: deque[_Event] = deque(maxlen=5)
        self.phase: Phase | None = None

    def invalidate(self) -> None:
        """Forget the mapping and evidence after a telemetry interruption."""
        self._previous = None
        self._events.clear()
        self.phase = None

    def observe(self, sample: PhaseObservation, *, now: datetime) -> Phase | None:
        """Add a fresh sample and return the confident phase, if established.

        Invalid or stale input invalidates the current mapping. Changes below
        100 W are not evidence. A qualifying P1 response must move opposite to
        the battery change by at least half its magnitude.
        """
        try:
            sample.validate(now=now)
        except (PhaseInputError, TypeError):
            self.invalidate()
            return None

        previous = self._previous
        self._previous = sample
        if previous is None:
            return self.phase

        battery_change = sample.battery_power_w - previous.battery_power_w
        if abs(battery_change) < SIGNIFICANT_CHANGE_W:
            return self.phase

        qualifying: set[Phase] = set()
        for phase in PHASES:
            phase_change = sample.phase_power_w[phase] - previous.phase_power_w[phase]
            if (
                phase_change * battery_change < 0
                and abs(phase_change) >= abs(battery_change) * MIN_RESPONSE_FRACTION
            ):
                qualifying.add(phase)

        if self.phase is not None and qualifying and self.phase not in qualifying:
            # A different phase responded while the stored phase did not. The
            # battery may have been moved, so previous evidence is discarded.
            self.phase = None
            self._events.clear()

        if sample.battery_power_w > 0:
            mode: Literal["charge", "discharge"] = "discharge"
        elif sample.battery_power_w < 0:
            mode = "charge"
        elif previous.battery_power_w > 0:
            mode = "discharge"
        else:
            mode = "charge"
        self._events.append(_Event(mode, frozenset(qualifying)))
        self._try_detect()
        return self.phase

    def _try_detect(self) -> None:
        """Require five events, both flow directions, and a decisive score."""
        if len(self._events) < 5:
            return
        if {event.mode for event in self._events} != {"charge", "discharge"}:
            return
        scores = {
            phase: sum(phase in event.qualifying_phases for event in self._events)
            for phase in PHASES
        }
        ranked = sorted(PHASES, key=scores.__getitem__, reverse=True)
        best, runner_up = ranked[:2]
        if scores[best] >= 4 and scores[best] >= 2 * scores[runner_up]:
            self.phase = best


def _finite(value: object) -> bool:
    """Reject bool values and non-finite numeric telemetry."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _as_utc(value: datetime, label: str) -> datetime:
    """Require a timezone-aware timestamp and compare it in UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise PhaseInputError(f"{label} timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def _require_fresh(timestamp: datetime, now: datetime, label: str) -> None:
    """Reject future or older-than-contract telemetry observations."""
    age = now - timestamp
    if age < timedelta(0) or age > MAX_AGE:
        raise PhaseInputError(f"{label} power reading is stale or from the future")
