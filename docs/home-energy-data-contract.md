# Home energy data contract

This contract defines the normalized inputs used by the HME-01 fixtures and
later adapters. Source data is validated before it reaches the planner. A
missing, non-finite, stale, or contradictory value is unavailable; it is never
silently replaced with zero.

## Normalized interval records

Each planner interval is a 15-minute interval with a timezone-aware UTC start
timestamp and a positive duration of 15 minutes. A rolling 24-hour UTC horizon
contains 96 records. Local display and weekday profiling use the configured
Home Assistant timezone, so repeated or skipped daylight-saving local times
remain distinct UTC intervals.

| Field | Unit | Contract |
| --- | --- | --- |
| `timestamp` | UTC datetime | Interval start; timezone information is required. |
| `duration` | seconds | Exactly 900 for the MVP control interval. |
| `import_price_per_kwh` | configured currency/kWh | Effective marginal household import price, including variable charges and applicable taxes; fixed charges excluded. Finite values may be negative. |
| `export_price_per_kwh` | configured currency/kWh | Effective marginal household export income after variable deductions and applicable taxes; finite values may be negative. Never copy the import value unless verified equivalent. |
| `currency` | ISO 4217 code | Same currency for both prices and degradation cost. |
| `load_kwh` | kWh/interval | Forecast total household consumption; finite and non-negative. Grid import alone is not total load. |
| `pv_kwh` | kWh/interval | Forecast PV energy; finite and non-negative. |

Input gaps, duplicate intervals, invalid durations, naive timestamps, and
non-finite values are errors. No interval is interpolated silently. Prices
and forecasts are normalized to UTC; local time is used only for display and
weekday/time profile matching.

## Price source: Home Assistant Nord Pool

Call Home Assistant's
[`nordpool.get_prices_for_date` action](https://www.home-assistant.io/actions/nordpool.get_prices_for_date/)
with a configured Nord Pool integration `config_entry`, requested market date,
market area, and currency. Store and consume the action response through its
response variable; it is a mapping from area code to a list of intervals. Each
interval has `start`, `end`, and `price`. The timestamps are UTC and `price` is
in the requested currency per MWh. Normalize the spot price with
`spot_price_per_kwh = price_per_mwh / 1000`.

The action accepts dates from two months in the past through tomorrow. Query
each Nord Pool market date needed to cover the rolling horizon. Tomorrow's
prices are normally published around 13:00 CET/CEST; before publication or on
action failure, report incomplete price coverage and do not dispatch a plan
that requires unavailable intervals. Nord Pool prices do not include VAT or
other additional household costs. The market may return hourly and
quarter-hourly market time units during its transition. Accept exactly 15- or
60-minute source intervals. Normalize quarter-hour intervals directly; expand
an aligned hourly interval into four 15-minute slots with the same base price.
Reject gaps, overlaps, unsupported durations, invalid timestamps, non-finite
prices, or inconsistent area/currency data.

## Import and export tariff adjustments

Store six explicit per-entry settings: import and export energy tax in
currency/kWh, VAT in percent, and handling fee in currency/kWh. Zero is a
valid user-selected value. Tax and handling fee may be signed to represent a
charge or deduction; VAT must be finite and in `[0, 100]`. All amounts use the
same currency as the Nord Pool action response.

For each direction, calculate the effective household price as
`(spot_price_per_kwh + energy_tax_per_kwh + handling_fee_per_kwh) * (1 + vat_percent / 100)`.
Apply the import settings to grid import cost and the export settings to grid
export income. This assumes both directions use the same Nord Pool area spot
price as the base, with differing terms represented by the respective tax,
VAT, and handling-fee settings. Fixed charges that do not change with battery
operation are excluded. Show each configured value and the resulting
effective prices; never treat an unset value as an invisible zero.

## PV forecast source: Open-Meteo

Use the configured Home Assistant PV forecast when available. Otherwise request
[Open-Meteo](https://open-meteo.com/en/docs) `global_tilted_irradiance` for the
configured latitude/longitude, panel tilt, and panel azimuth. This variable is
W/m² averaged over the preceding hour in hourly data; 15-minute data is a
preceding 15-minute average where available. Normalize each value to its
represented UTC interval, then estimate PV interval energy as
`irradiance_w_m2 * duration_hours * capacity_kwp / 1000 * (1 - losses_fraction)`.
PV capacity is kWp and must be finite and greater than zero; panel tilt is
degrees from horizontal in `[0, 90]`; azimuth follows Open-Meteo's convention
in degrees in `[-180, 180]` (0° south, -90° east, 90° west); system losses are
a percentage in `[0, 100]`. If the selected model does not return tilted
irradiance, report the forecast as unavailable and require an HA PV forecast
entity; do not silently treat horizontal radiation as panel-plane radiation.
Do not label radiation itself as PV power or energy.

Request Unix timestamps/UTC and convert to the Home Assistant timezone only for
display and local profile work. Preserve hourly versus 15-minute resolution.
When only hourly data is available, distribute the derived hourly PV energy
evenly over four quarter-hour intervals and mark that resolution. Reject
missing/duplicate times, unsupported units, non-finite or negative radiation,
and unconfigured PV system assumptions.

## Household load history

The source must represent whole-house consumption, not grid import alone. Use
the median for matching weekday and quarter-hour slots over up to the latest 28
days and require at least 14 complete usable days. Prefer recent 5-minute
Recorder statistics to form quarter-hour values. If only long-term hourly
statistics are available, divide each hourly energy value evenly across its
four quarter-hour slots and mark the resulting profile hourly-resolution.
Accept a consumption energy entity in kWh (`device_class: energy`,
`state_class: total` or `total_increasing`) or a power entity in W
(`device_class: power`, `state_class: measurement`) whose recorded mean can be
integrated over each source interval. Convert both to kWh before making the
profile. Reject a source that is not total household use, has incompatible
units/state class, has unresolvable resets, or has gaps; insufficient coverage
remains a visible waiting/error state.

## HomeWizard P1 phase readings and caps

Use the existing Home Assistant L1/L2/L3 active-power entities from the
[HomeWizard integration](https://www.home-assistant.io/integrations/homewizard/),
in watts. The P1 sign convention is positive for grid import and
negative for generation/export. Require all three phase values to be finite,
numeric, and no older than 30 seconds at dispatch; pair a battery reading and
P1 observation only when their timestamps are no more than 10 seconds apart.
The HomeWizard P1 can update at the smart meter's 1- or 10-second cadence, so a
30-second freshness limit allows normal reporting delay while detecting stale
telemetry.

Configure finite, non-negative import and export magnitude caps in watts for
each phase; zero disables flow in that direction.
For a detected battery phase, enforce the signed grid range
`-export_cap_w <= projected_phase_grid_power_w <= import_cap_w`. Wattomaton
normalizes battery AC power as positive for discharge to the home/grid and
negative for charging. When replacing an existing setpoint, compute
`projected_phase_grid_power_w = measured_phase_grid_power_w -
(target_battery_power_w - measured_battery_power_w)` because the P1 reading
already includes the battery's current contribution.

Until phase detection is confident, cap discharge at 800 W and allow charging
up to the normal battery limits. In this unresolved phase state, per-phase caps
cannot be applied. Do not issue a calibration power command. If P1 readings are
missing or stale, pause control and request idle.

### Passive phase inference

Pair battery-power and all three P1 readings at observation times with maximum
10-second skew. Battery power for this comparison is normalized AC power at
the grid connection, positive for discharge and negative for charge. A
significant event is an AC battery power change of at least 100 W. For each
event, a phase response qualifies when its P1 power change has the opposite
sign and a magnitude at least half the battery power change; discharge should
reduce grid import on the connected phase, and charging should increase it.
The phase response score is the count of qualifying events in the five-event
window. Ignore an event if the paired values are stale, incomplete, or not
time-aligned.

Mark a phase detected only after at least five significant non-overlapping
events, including at least one charging and one discharging event, identify the
same phase; at least four of the five events must qualify for that phase, and
its response score must be at least twice the runner-up phase score. Until
then, report `unknown`. A contradictory event is one where another phase
qualifies and the stored phase does not; it invalidates the stored mapping and
returns to the unknown-phase limits. A nonqualifying event alone does not
change the mapping. Collect a new qualifying window before reapplying phase
caps. Telemetry interruption or Home Assistant restart also invalidates the
mapping. These initial thresholds are fixtures/contracts and must be checked
against the real ZDA2601 response before hardware support is claimed.

## Battery telemetry and command contract

The normalized adapter reports a timezone-aware UTC observation timestamp,
finite state of charge as a percentage in `[0, 100]`, grid-side AC power in
watts (positive discharge, negative charge), finite non-negative charge and
discharge AC power limits in watts, capacity in kWh when available, and minimum
SOC reserve as a percentage in `[0, 100]` when the device reports it. A
reported telemetry value older than 30 seconds is stale for dispatch. If the
device exposes only battery-side DC power, the adapter must not label it AC
power; any conversion must be verified for the model before phase limits use
it. Missing reserve is unsupported/unavailable and is not replaced with a
hard-coded value.

The adapter accepts bounded signed AC power targets: positive discharges,
negative charges, and zero means idle. Targets must respect device-reported
charge/discharge limits and user-configured limits; the stricter bound wins.
The 800 W unknown-phase discharge bound is an additional Wattomaton rule. Idle
is a zero-power command, followed by no scheduled command after control is
paused or the entry is unloaded.

Degradation calculator inputs are finite and positive for investment, usable
capacity, RTE, and equivalent full cycles; EOL SOH is finite in `(0, 1]`.

The [zenSDK supported-products list](https://github.com/Zendure/zenSDK) does not
currently list the SolarFlow 3000 Mix AC+ (ZDA2601). The
[user manual](https://cdn.shopify.com/s/files/1/0722/0956/3903/files/SolarFlow_3000_Mix_AC__User_Manuel_EN_DE_FR_NL_20260524_removed.pdf?v=1779688169)
and [product FAQ](https://support.zendure.com/portal/en/kb/balcony-solar-energy-system/solarflow-3000-mix-ac/product-faq)
give differing ratings for battery-side charge/discharge and AC grid output,
and do not establish local property names or command semantics. Therefore, no
ZDA2601 protocol field, firmware mapping, or hardware limit is frozen from
another model or from battery-side ratings. HME-05 must verify these against
the actual device and firmware.

### Read-only HME-01 observation

On 2026-12-24, a read-only `GET /properties/report` to the user-provided
device returned product string `solarFlow3000MixAC+`, confirming the selected
model is present and the local report endpoint responds. The response included
`packData[0].softVersion = 4147`; the generic zenSDK property reference labels
`softVersion` as a firmware version, so record `4147` as the raw pack firmware
identifier without interpreting it as a semantic release number.

The report also exposed `minSoc`, `socSet`, `outputLimit`, `inverseMaxPower`,
`chargeMaxLimit`, `chargeAvailPower`, and `dischargeAvailPower`. The
[Chinese zenSDK property table](https://github.com/Zendure/zenSDK/blob/main/docs/zh_properties.md)
defines `minSoc` raw values 0–500 as 0–50% and `socSet` raw values 700–1000 as
70–100%, so both use tenths of a percentage point. This report's raw
`minSoc = 100` normalizes to a 10% reserve and `socSet = 1000` to a 100% target.
The generic SDK describes `outputLimit` and `inverseMaxPower` as output-power
properties and `chargeMaxLimit` as maximum charge power. No control/write
request was made, so zero-power idle semantics and setpoint property behavior
remain unverified. The IP address and device serial number are deliberately
not stored here.

## Degradation cost

Inputs are replacement investment (configured currency), beginning-of-life
usable battery-side capacity (kWh), AC round-trip efficiency (fraction in
`(0, 1]`), equivalent full cycles (positive), and EOL state of health (fraction
in `(0, 1]`). All values must be finite and positive except EOL SOH, which may
be 1. If separate efficiencies are unavailable, discharge efficiency is
`sqrt(RTE)`. Average capacity retention is `(1 + EOL_SOH) / 2`.

`lifetime_delivered_kWh = usable_capacity_kWh * equivalent_full_cycles * ((1 + EOL_SOH) / 2) * discharge_efficiency`

`wear_cost_per_delivered_kWh = replacement_investment / lifetime_delivered_kWh`

Apply wear cost once to delivered AC discharge energy. Missing inputs produce
an unavailable calculated value and keep arbitrage paused. An explicit direct
cost override or explicit zero-wear choice is distinguishable from a
calculated value; missing data never means zero.

## Fixture index

The JSON examples under `tests/fixtures/hme01/` are synthetic contract fixtures,
except for `zendure_soc_scale_observed.json`, which is a sanitized read-only
hardware observation with the device serial and IP omitted. The fixtures cover the Nord Pool
area-keyed action response with prices in currency/MWh, quarter-hour and hourly
intervals, a negative price, a missing quarter, and UTC intervals crossing the
Amsterdam spring DST transition; distinct import/export tax/VAT/fee settings;
hourly and 15-minute Open-Meteo tilted irradiance with a missing quarter and
the same local DST transition; five-event phase detection, ambiguous phase
evidence, stale input, and phase change; and representative load/normalized
interval values.
