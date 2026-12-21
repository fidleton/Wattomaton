"""Provider-neutral battery data and control contract."""

from dataclasses import asdict, dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class BatteryConfiguration:
    """Persist the identity and planner-facing limits for one battery."""

    battery_id: str
    provider: str
    capacity_kwh: float
    min_soc_percent: float
    max_soc_percent: float
    max_charge_power_kw: float
    max_discharge_power_kw: float
    charge_efficiency: float
    discharge_efficiency: float

    @classmethod
    def from_mapping(cls, values: dict[str, Any]) -> BatteryConfiguration:
        """Rehydrate a battery configuration saved in config-entry options."""
        return cls(**values)

    def as_mapping(self) -> dict[str, Any]:
        """Serialize this battery configuration for config-entry options."""
        return asdict(self)


@dataclass(frozen=True)
class BatteryDiscovery:
    """Describe generic battery capabilities reported by an adapter."""

    max_charge_power_kw: float
    max_discharge_power_kw: float


@dataclass(frozen=True)
class BatteryStatus:
    """Represent the provider-neutral state values used by the planner."""

    soc_percent: float
    charge_power_kw: float
    discharge_power_kw: float


class BatteryAdapter(Protocol):
    """Expose provider-independent discovery, status, and power control."""

    async def async_discover(self) -> BatteryDiscovery:
        """Find and verify one device at the configured local endpoint."""

    async def async_get_status(self) -> BatteryStatus:
        """Return the battery's current state in normalized units."""

    async def async_set_power(self, power_kw: float) -> None:
        """Set battery power; positive charges and negative discharges."""
