"""Typed data records used by the Wattomaton planner."""

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class IntervalRecord:
    """Represent aligned forecast and tariff values for one market interval.

    ``timestamp`` identifies the interval start, ``duration`` is a timedelta,
    import/export prices are effective household rates in ``currency`` per
    kWh, and load/PV are energies in kWh over this interval.

    ``import_price_per_kwh`` is the marginal amount the household pays for
    importing one additional kWh during this interval. Include the energy rate,
    variable tariff charges, and applicable taxes/VAT; exclude fixed charges
    that do not change with consumption or battery operation.
    ``export_price_per_kwh`` is the marginal net amount the household receives
    for exporting one additional kWh, after applicable export deductions and
    taxes/VAT. Both values must reflect the household's tariff, not wholesale
    market prices alone, unless those are in fact the effective household
    rates. They use the same currency and interval. Battery degradation cost
    is separate from these electricity prices.
    """

    timestamp: datetime
    duration: timedelta
    import_price_per_kwh: float
    export_price_per_kwh: float
    currency: str
    load_kwh: float
    pv_kwh: float
