# Home energy management MVP plan

## Goal

Build Wattomaton into a Home Assistant custom integration that schedules a
home battery around day-ahead electricity prices. It should use solar PV for
the home first when that is economically sensible, charge the battery when
energy is cheap, and discharge or export when the value is higher. The
objective is the household's expected net energy cost, including export income
and an estimate of battery wear.

The MVP supports one home, one battery, one aggregate household load, and one
PV system. It does not control individual appliances. The battery is the
actuator that shifts energy between PV, the home, and the grid.

## MVP boundaries

### Included

- Install Wattomaton as a HACS custom integration and add it through the Home
  Assistant UI.
- Configure one supported Zendure battery through a config flow and local
  provider adapter.
- Fetch day-ahead electricity prices by calling the Home Assistant Nord Pool
  integration's `nordpool.get_prices_for_date` action. Configure the Nord Pool
  config entry, market area, and currency. Keep action response details behind
  an adapter.
- Let the user configure energy tax, VAT, and handling fee separately for
  import and export. Apply these settings to the Nord Pool spot price to form
  effective household prices.
- Use a configured Home Assistant PV forecast when available; otherwise use
  Open-Meteo solar-radiation forecasts plus the configured PV system details to
  estimate PV production.
- Select Home Assistant entities for household import/export, live PV
  production, aggregate household consumption history, and battery telemetry
  where needed. Select the HomeWizard P1 L1/L2/L3 active-power entities and
  configure import/export power caps for each phase. Use the battery-reported
  minimum SOC reserve as the default reserve.
- Build the household-load forecast from Home Assistant Recorder/Energy
  Dashboard history; setup does not require a separate future-load forecast
  entity.
- Normalize timestamped prices and forecasts to a documented Wattomaton input
  format. Convert Nord Pool action prices to currency/kWh and apply the
  configured import/export tax, VAT, and handling fee before enabling dispatch.
- Build and refresh a 24-hour battery schedule from price, PV, household-load,
  battery, and per-phase grid data. Infer the battery's connected phase from
  naturally occurring battery power changes and the corresponding P1 phase
  readings.
- Show current inputs, planned charge/discharge, expected energy cost, and
  control status as Home Assistant entities.
- Allow the user to pause and resume automatic control without removing the
  integration.
- Respect battery limits and fall back safely when required inputs or device
  communication are unavailable. Until the battery phase is detected, cap
  discharge at 800 W and allow charging up to the battery's normal limits.

### Deferred

- Direct control of EV chargers, heat pumps, or individual household loads.
- Multiple batteries, sites, or coordinated households.
- Machine-learning or weather-aware household-load forecasts. The MVP uses a
  simple historical consumption profile from Home Assistant; measured load/PV
  entities provide live feedback.
- Wholesale-market bidding, ancillary services, and guaranteed profit claims.
- Learning or adapting tariff rules automatically.

## User experience and lifecycle

1. The user installs Wattomaton from HACS, restarts Home Assistant, and adds
   **Wattomaton** under **Settings > Devices & services**.
2. The config flow discovers or configures a supported Zendure battery,
   collects its local connection details and relevant Home Assistant input
   entities, including the recorded aggregate household-consumption source,
   the HomeWizard P1 phase power entities and per-phase import/export caps, and
   selects the Nord Pool config entry, market area, currency, and separate
   import/export energy tax, VAT, and handling fee values. If an HA PV forecast
   entity is not selected, it also collects the location and PV system details
   needed to estimate output from Open-Meteo solar-radiation forecasts. It validates
   history coverage, units, timestamps, phase data, and required price coverage
   before enabling automatic control. Phase detection uses passive
   observations; no calibration power command is issued.
3. Wattomaton creates a device and entities for battery telemetry, the active
   plan, expected cost, and control state. Configuration can be changed through
   the integration's options flow.
4. An **Automatic control** switch pauses or resumes dispatch while leaving
   monitoring available. It starts off; setup commands the battery to idle with
   zero charge/discharge power. The user must explicitly enable control after
   setup validation. While the phase is unknown, discharge is limited to 800 W
   and charging may use the normal battery limits; once detected, the
   configured phase caps apply to both directions.
5. Disabling the config entry in Home Assistant stops Wattomaton's polling and
  control tasks. Before unload or removal, Wattomaton sends an idle command
  with zero charge/discharge power. If the device rejects the command or is
  unreachable, Wattomaton reports that idle was not confirmed, then stops its
  tasks. Removing an entry must not silently erase the battery's own limits or
  settings.
6. On resume or Home Assistant restart, Wattomaton validates fresh telemetry
  and price coverage, computes a new plan, and only then issues a control
  command. If control is still off, it commands idle instead of restoring an
  old setpoint. If validation fails, it remains paused, requests idle, and
  reports the reason.

The pause switch is the normal operator control. Home Assistant's config-entry
enable/disable action is the full integration lifecycle control. Every
transition from active control to paused, disabled, or unloaded sends one idle
command before stopping schedule dispatch. After that command, neither path
may send another scheduled power target; unload also cancels background work.

## Architecture

Keep the Home Assistant integration thin and separate the energy calculation
from device and data-source details:

- **Config flow and options:** collect Zendure device settings and relevant
  entity IDs, time zone, price currency, operating limits, the user's control
  choice, the Nord Pool config entry/area/currency, separate import/export
  energy-tax, VAT, and handling-fee values, the HomeWizard P1 L1/L2/L3
  active-power entities, per-phase import and export caps, and the
  battery-specific wear-calculator inputs. Require explicit tariff adjustment
  values, with zero allowed; show the user the effective-price calculation.
- **Input adapters:** normalize Home Assistant entity states and attributes
  plus the Nord Pool action response and optional Open-Meteo API responses into
  timestamped prices, PV/load forecasts, and live telemetry. Normalize battery
  power as positive for discharge and negative for charge; normalize P1 phase
  power as positive for grid import and negative for export. Validate missing values, units,
  stale data, duplicate intervals, and daylight-saving time transitions.
- **Household-load forecast:** read recorded aggregate consumption from Home
  Assistant Recorder/Energy Dashboard history and build a simple next-day
  profile. Use the median for matching weekday/time slots over the latest 28
  days, and require at least 14 complete days of usable history. Prefer
  recent 5-minute Recorder statistics to estimate quarter-hour shape. Home
  Assistant retains those short-term statistics only for the configured
  recorder retention period (10 days by default), while long-term statistics
  are hourly and retained indefinitely. If only hourly long-term statistics
  are available, divide each forecast hour evenly among its four quarter-hour
  intervals and mark the forecast as hourly-resolution. The selected source
  must represent total household consumption; grid import alone undercounts
  load when PV or battery power supplies the home. [Home Assistant statistics
  retention and resolution](https://www.home-assistant.io/docs/configuration/long-term-statistics/).
- **Battery adapter:** expose normalized telemetry, capability limits, and a
  bounded charge/discharge command. The first adapter targets Zendure and uses
  the [Zendure zenSDK local-control reference](https://github.com/Zendure/zenSDK).
  The minimum SOC reserve default comes from the battery entity/report when
  available; do not silently substitute a hard-coded reserve if it is absent.
- **Phase detector and limits:** passively infer the battery phase from
  timestamp-aligned changes in normalized battery power and HomeWizard P1
  active power on L1/L2/L3. Use repeated observations and report the phase as
  unknown when evidence is insufficient or ambiguous. Per-phase import/export
  caps apply after detection. While phase is unknown, limit discharge to 800 W
  and permit charging up to normal battery limits. Recheck fresh P1 readings
  before dispatch; invalidate and re-detect after a battery telemetry
  interruption or restart, and if continued observations indicate a phase
  change. If P1 readings are missing or stale, use the existing safe pause and
  idle behavior.
- **Planner:** operate on normalized interval records and return a schedule
  with expected costs, per-phase cap constraints, and the assumptions used. It
  must not call Home Assistant services or device APIs directly. For a detected
  phase, calculate projected grid power as `phase_grid_power_w -
  battery_power_w` and constrain it between the configured negative export cap
  and positive import cap. While phase is unknown, apply the 800 W discharge
  ceiling and normal battery charging limits instead.
- **Coordinator:** refresh inputs, recompute at interval boundaries and when
  material inputs change, persist/recover configuration, and dispatch the
  current setpoint through the adapter.
- **Entities and diagnostics:** expose status and plan data, and provide
  useful setup and runtime errors without logging credentials.

The existing `custom_components/wattomaton/models.py` `IntervalRecord` is a
starting point for normalized interval data. Implementation should extend or
replace it only as needed to represent forecast load, forecast PV, effective
buy/sell prices, currency, and interval timing consistently.

## Selected first adapters

- **Battery — Zendure SolarFlow 3000 Mix AC+.** This is the first hardware
  validation target (model ZDA2601). Use Zendure's zenSDK documentation as the
  local discovery/status/control reference and record the tested firmware. The
  zenSDK supported-products list currently does not name the SolarFlow 3000
  Mix AC+; HME-05 must verify its local API and property mapping directly
  before claiming support. Do not infer compatibility from another SolarFlow
  model. The product documentation currently gives candidate wear-calculator
  values of 8.0384 kWh rated battery energy, 90% AC RTE, 10,000 cycles, and 70%
  EOL SOH. Verify the cycle-life energy basis and usable SOC window before
  using these as model defaults. See the [product page](https://www.zendure.nl/products/solarflow-3000-mix-ac),
  [user manual](https://cdn.shopify.com/s/files/1/0722/0956/3903/files/SolarFlow_3000_Mix_AC__User_Manuel_EN_DE_FR_NL_20260524_removed.pdf?v=1779688169),
  and [zenSDK supported products](https://github.com/Zendure/zenSDK).
- **Grid phase telemetry — HomeWizard P1 through Home Assistant.** Select the
  existing HomeWizard integration's L1/L2/L3 active-power entities; do not add
  a separate direct meter connection. Home Assistant documents these readings
  in watts, with negative values when power is generated
  ([HomeWizard integration](https://www.home-assistant.io/integrations/homewizard/)).
  Require user-configured import and export caps for each phase. Detect the
  battery's phase passively by correlating repeated, timestamp-aligned battery
  power changes with the inverse change in one phase's grid power. Never guess
  a phase from a single or ambiguous observation. A phase change after moving
  the plug must be detected from subsequent readings; phase limits are
  re-applied after the mapping is confirmed. Zendure documents Smart CT
  operation with selected individual or all three phases
  ([Smart CT guidance](https://support.zendure.com/portal/en/kb/articles/how-to-use-smart-ct-mode));
  HME-05 must verify the selected model's measured response.
- **Prices — Home Assistant Nord Pool integration.** Call the
  [`nordpool.get_prices_for_date` action](https://www.home-assistant.io/actions/nordpool.get_prices_for_date/)
  for the configured Nord Pool config entry, market area, currency, and each
  market date needed to cover the rolling horizon. The response is keyed by
  area and contains `start`, `end`, and `price`; timestamps are UTC and price
  is in the requested currency per MWh. Divide `price` by 1000 to obtain the
  spot price in currency/kWh. The action supports dates from two months ago
  through tomorrow, and tomorrow's data is generally published around 13:00
  CET/CEST. Treat unavailable tomorrow data as incomplete coverage and do not
  dispatch a plan requiring it. The market can return a mix of hourly and
  15-minute intervals during its MTU transition; preserve source intervals and
  repeat an hourly value across its four aligned quarter-hour schedule slots.
  Reject gaps, overlaps, unsupported interval lengths, and malformed prices.
  Nord Pool prices do not include VAT or other household charges, so apply the
  separately configured tariff adjustments described below.
- **Import/export price adjustments.** Configure separate import and export
  energy tax and handling fee amounts in currency/kWh and VAT rates in percent.
  For each direction, calculate
  `(spot_price_per_kwh + energy_tax_per_kwh + handling_fee_per_kwh) * (1 + vat_percent / 100)`.
  Fees and taxes may be signed to represent charges or deductions; VAT must be
  finite and in `[0, 100]`. The six values are explicit user settings; zero is
  valid and must be shown as the selected value. These adjustments define the
  household marginal rates used by the planner. Fixed charges that do not
  change with operation are excluded.
- **Load forecast — Home Assistant history.** Do not require a future-load
  forecast entity. Build the baseline from the user's recorded whole-home
  consumption data, such as the entity or total represented in the Energy
  Dashboard. If the available history only represents grid import, require a
  total-consumption sensor or a derived consumption series that includes PV
  and battery contributions.
- **SOC reserve.** Initialize the reserve from the selected Zendure battery
  entity/report. Preserve that value as the normal default; any user override
  must be explicit and constrained by the device capability. If the selected
  model does not expose a reserve value, make that a setup requirement or a
  clearly reported unsupported capability rather than inventing a default.
- **Degradation-cost calculator.** Store these inputs for each battery system
  and calculate a per-delivered-kWh wear cost:
  - replacement investment in the price currency (current cost to replace the
    battery system, including components that must be replaced with it);
  - beginning-of-life usable battery-side capacity in kWh, for the operating
    window used by the cycle-life rating;
  - AC round-trip efficiency as a fraction from 0 to 1;
  - equivalent full cycles until end of life;
  - end-of-life state of health as a fraction from 0 to 1.

  The MVP assumes capacity fades linearly from 100% to the EOL state of health.
  Estimate average capacity retention as `(1 + EOL_SOH) / 2`. If the
  manufacturer provides separate charge and discharge efficiencies, use its
  discharge efficiency to convert battery-side capacity to delivered AC
  energy. If only RTE is available, assume symmetric conversion and use
  `sqrt(RTE)` as discharge efficiency. Calculate:

  `lifetime_delivered_kWh = usable_capacity_kWh * equivalent_full_cycles * ((1 + EOL_SOH) / 2) * discharge_efficiency`

  `wear_cost_per_delivered_kWh = replacement_investment / lifetime_delivered_kWh`

  Store and display the calculated cost in the electricity price currency. The
  planner applies it once to delivered AC discharge energy. RTE also remains in
  the energy balance, where the model charges more input energy than it later
  delivers; it must not add the same wear cost again on charging. This is a
  linear cycle-wear estimate, not a calendar-aging or depth-of-discharge aging
  model. Use a manufacturer's lifetime AC-throughput figure directly when
  available and its throughput boundary is clear; record that basis in place
  of estimating it from cycles and capacity.

  If a required input is missing, show the calculated cost as unavailable and
  keep automatic arbitrage paused. Permit a user to enter a direct
  `currency/kWh delivered` override, or explicitly select a zero wear cost;
  never infer zero from missing data. Record whether the value is calculated
  or overridden and keep the inputs with the battery config entry.
- **PV forecast — Open-Meteo when needed.** Prefer a configured HA entity that
  already provides PV production forecasts. Otherwise query the [Open-Meteo
  Weather Forecast API](https://open-meteo.com/en/docs) for solar radiation and
  estimate site PV output using configured system capacity, panel tilt and
  azimuth, and inverter/system-loss assumptions. Open-Meteo supplies weather
  and irradiance values, not a finished household PV-power forecast. Its
  quarter-hour radiation availability varies by location/model; preserve the
  returned resolution and use a documented resampling policy when only hourly
  values are available. For daylight-saving-safe timestamps, request Unix
  times and convert using the Home Assistant time zone.

## Planning and dispatch rules

For each market interval, estimate the energy balance using forecast household
load and PV production. Evaluate battery charge, idle, and discharge actions
subject to the battery's state-of-charge, charge/discharge power, capacity, and
round-trip efficiency limits. Choose the schedule with the lowest expected
net cost:

`grid import cost - grid export income + estimated battery degradation cost`

Use Nord Pool spot prices plus the separately configured import/export energy
tax, VAT, and handling fee to calculate effective marginal household rates.
Fixed charges that do not change with operation are excluded. The
planner should avoid simultaneous charge and discharge and should not export
energy that is reserved to meet the configured minimum state of charge or
household needs.

Use a rolling 24-hour horizon and replan as actual telemetry replaces
forecasts. Commands are bounded by adapter-reported limits and configured
limits; the more restrictive value wins. Use a documented 15-minute control
interval aligned to the normalized Nord Pool intervals and supported by the battery,
with timestamps interpreted in the configured Home Assistant time zone and
converted safely around daylight-saving changes. Use the minimum SOC reserve
reported by the Zendure reserve-setting entity/report as the default lower
bound for the schedule.

For phase-aware dispatch, use the latest fresh HomeWizard P1 L1/L2/L3 readings
and the inferred battery phase. Once the phase is known, cap each target so the
projected power on that phase remains within its configured import and export
limits, then recheck the readings immediately before dispatch. Until the phase
is known, cap discharge at 800 W and allow charging up to the battery's normal
limits. If the P1 phase readings are missing or stale, pause control and
request idle. Do not issue a calibration power command to identify the phase.

Use the calculated wear rate in currency per delivered AC kWh. For each
discharge interval, add `discharge_energy_ac_kWh * wear_cost_per_delivered_kWh`
once. Account for RTE separately in the energy balance and tariff cost: one
delivered kWh requires approximately `1 / RTE` kWh of AC charging energy over a
complete charge/discharge cycle. A rolling-horizon plan must not make a charge
at the end of the horizon look wear-free; include the expected later discharge
or equivalent terminal-energy accounting, while charging wear only once per
cycle.

If prices are missing or stale, forecast coverage is invalid, telemetry is
unavailable, or the battery rejects a command, do not issue speculative
arbitrage commands. Transition to paused and request zero charge/discharge
power, then expose whether the battery confirmed idle. If the battery is
unreachable or rejects idle, report that failure clearly. Wattomaton reports
expected savings from forecasts, not guaranteed profit.

## Main entities

Exact entity names can follow Home Assistant conventions during
implementation, but the MVP should provide equivalents of:

- **Automatic control** (`switch`): enable or pause schedule dispatch.
- **Battery state of charge** (`sensor`): live normalized percentage.
- **Battery power** (`sensor`): live signed charge/discharge power.
- **Grid power by phase** (`sensor`, L1/L2/L3): live signed HomeWizard P1
  active power in watts; negative values indicate generation/export.
- **Detected battery phase** (`sensor`): L1, L2, L3, or unknown, with detection
  status and the latest observation time.
- **Per-phase power limits** (`sensor` or plan attributes): configured import
  and export caps and the currently effective battery power bound for each
  phase.
- **Household load forecast** (`sensor`): estimated consumption for the next
  interval, with the historical window and source resolution available as
  attributes.
- **Planned battery action** (`sensor`): idle, charge, or discharge, with the
  active target power and next change time.
- **Expected net energy cost** (`sensor`): forecast import cost minus export
  revenue for the planning horizon, with currency and horizon attributes.
- **Calculated battery wear cost** (`sensor`): estimated cost per kWh of AC
  energy delivered by the battery, with the input values and assumptions in
  attributes.
- **Plan status** (`sensor`): ready, paused, waiting for data, or error, with a
  concise reason and last successful refresh time.

Sensitive connection details must be stored using Home Assistant config-entry
data and must never appear in entity attributes or logs.

## Implementation tracker

This section is the source of truth for progress across branches and chat
sessions. The IDs are stable: keep them when implementation details change.
At the start of a work session, read this tracker and the evidence log, then
continue with the first unchecked step whose prerequisites are complete. Mark
a step complete only after its automated checks and stated Home Assistant
checks pass. If a later change breaks a completed check, reopen the step and
add a note to the evidence log.

Status is represented by the checkbox: `[ ]` means open and `[x]` means
complete. Put design decisions in the relevant step's evidence entry instead
of relying on chat history. Do not record credentials, tokens, or private
household data in this file.

### Steps

- [x] **HME-01 — Freeze the data and battery contracts.** Define units,
  timestamp/time-zone behavior, the Nord Pool action response and price-unit
  mapping, Zendure capabilities, Open-Meteo solar-radiation units/resolution
  and PV system
  assumptions, Recorder history input and resolution, load-profile window,
  HomeWizard P1 phase-power sign and freshness behavior, per-phase caps,
  normalized battery-power sign, passive phase-inference evidence/confidence
  rules, 800 W unknown-phase discharge limit, normal-limit charging while the
  phase is unknown, 15-minute control interval, and zero-power idle command.
  Record the SolarFlow 3000 Mix AC+ (ZDA2601) firmware available for development
  and document the property/limit mappings visible from read-only telemetry.
  Define explicit import/export energy
  tax, VAT, and handling-fee inputs and the effective-price calculation.
  Define the degradation-cost inputs, calculation, units, and missing-data
  behavior from the calculator
  section. Add representative fixtures, including negative prices, missing
  intervals, daylight-saving transitions for price/weather data, and repeated,
  ambiguous, stale, and phase-changing battery/P1 power observations. Preserve
  a sanitized read-only ZDA2601 report fixture for its documented SOC scaling;
  exclude the device IP and serial.
  The contract is documented in
  [home-energy-data-contract.md](home-energy-data-contract.md), with synthetic
  examples in `tests/fixtures/hme01/`. The Nord Pool action contract specifies
  area-keyed UTC `start`/`end` intervals and prices in requested currency/MWh;
  preserve both hourly and quarter-hour examples and validate conversion.
  The zenSDK supported-products list does not
  include the ZDA2601. A sanitized, read-only report observation is documented
  in the contract: it returned the expected product string, raw pack
  `softVersion`, `minSoc`, and `socSet` values. The Chinese SDK table defines
  the SOC properties in tenths of a percentage point; raw `minSoc = 100` is a
  10% reserve. The report exposes current available charge/discharge power
  and candidate limit properties, but read-only data does not establish their
  settable ranges or command behavior. The normalized contract defines zero W
  as idle and bounded signed AC targets; hardware support for those semantics
  remains an HME-05 verification item. No property write or active calibration
  was sent to the physical battery. **Done when:** the documented normalized
  fields have units and validation rules; fixtures cover the stated edge cases;
  and fixture regression checks pass. Read-only hardware facts are recorded
  separately from unverified command/property mappings.

- [x] **HME-02 — Make the integration discoverable and installable.** Replace
  the placeholder setup with a valid `wattomaton` config entry flow and unload
  path. Add the minimum translations, manifest metadata, and tests for setup,
  duplicate entries, and unload. Add the test-only simulated battery and
  controllable HomeWizard P1 phase fixtures here so later stages can be checked
  without real hardware; never expose the simulator as a production provider.
  The simulator is in `dev_custom_components/wattomaton_dev_simulator` and is
  mounted only by the development container.
  **Done when:** tests pass and, in the
  development Home Assistant UI, Wattomaton appears under **Add integration**,
  can be added with the simulator, survives a restart, shows test battery/P1
  entities, and can be removed without startup errors.

- [ ] **HME-03 — Configure and validate inputs.** Implement the Nord Pool action
  adapter and optional Open-Meteo PV forecast adapter, plus
  normalization for prices, historical household consumption, derived load
  forecasts, live home/PV measurements, Zendure telemetry, and HomeWizard P1
  L1/L2/L3 power. Configure per-phase import/export caps and passively infer the
  battery phase from repeated, timestamp-aligned power changes. Validate Nord
  Pool response areas, UTC timestamps, currency/MWh conversion, 15-minute and
  hourly intervals, negative prices, missing intervals, and the separate
  import/export adjustment calculations. Validate PV configuration and
  irradiance conversion, preserve source resolution, and
  test DST conversion. Reject or clearly report bad units, stale data, gaps,
  duplicate timestamps, invalid intervals, and insufficient load history.
  **Done when:** fixtures cover valid and invalid inputs, including Nord Pool
  quarter-hour/hourly responses and tariff adjustments, Recorder
  five-minute/hourly statistics and both quarter-hour/hourly solar data, and
  the installed development integration shows its history-derived load
  forecast, L1/L2/L3 readings, detected or unknown phase status, and a useful
  waiting/error state for invalid data.

- [ ] **HME-04 — Implement and verify the planner.** Build a deterministic
  rolling-horizon planner with battery efficiency, the calculated or
  overridden degradation cost, power and state-of-charge limits, per-phase
  import/export caps after phase detection, the 800 W discharge ceiling while
  the phase is unknown, normal battery-limit charging while unknown, and no
  simultaneous charging/discharging. Model charge and discharge efficiency as
  power-dependent when battery data supports it, including fixed auxiliary or
  standby losses where measurements include them; retain scalar RTE as an
  explicit fallback when no curve is available. Compare plans using the
  expected operating power and avoid assuming low-power cycling has the same
  RTE as operation near rated power. Add hysteresis and a configurable minimum
  mode dwell time so small plan changes do not repeatedly switch the battery
  between charge, idle, and discharge; safety pauses and explicit user pause
  still take effect immediately. **Done when:** tests cover historical
  weekday/hour load-profile generation, hourly-to-quarter-hour allocation,
  insufficient history, the wear-cost formula, units, invalid/missing inputs,
  scalar and power-dependent RTE handling, mode hysteresis/dwell behavior,
  immediate safety pause, and one-time accounting of wear on delivered energy;
  the installed integration displays calculated load and wear forecasts,
  detected and unknown phase cases, and expected plans for fixtures with known
  answers.

- [ ] **HME-05 — Connect the first battery adapter.** Implement and validate
  telemetry and bounded setpoint commands for the SolarFlow 3000 Mix AC+
  (ZDA2601), using the [zenSDK local-control reference](https://github.com/Zendure/zenSDK)
  and confirming model-specific API support. Read the battery-reported reserve
  setting for the default SOC floor and verify the device's zero-power idle
  command. Validate passive phase inference from measured battery and P1 power
  changes while charging and discharging, and verify re-detection after the
  battery is moved to another phase. Record whether telemetry or manufacturer
  data provides separate charge/discharge efficiency at different power
  levels, the AC measurement boundary, and any included auxiliary/standby
  consumption; do not infer a curve from unsupported device properties. The
  test-only simulator was introduced in
  HME-02 and remains the routine Home Assistant test path.
  **Done when:** adapter tests prove the command bounds and reserve mapping,
  phase response is verified on hardware, and the development integration can
  configure the simulator, display telemetry, and issue a recorded test
  command. Validate the real adapter against the selected Zendure battery
  before claiming hardware support.

- [ ] **HME-06 — Add scheduling, pause/resume, and safe failure behavior.**
  Replan on interval boundaries and relevant input changes, persist the
  explicit control choice, and handle entry disable/unload and restart. Add
  a dispatch-side guard that preserves the planner's minimum mode dwell time
  and hysteresis across frequent replans, while allowing safety conditions,
  pause, disable, and unload to command idle immediately.
  tests proving that pause/disable sends zero charge/discharge power, no
  scheduled target follows the idle command, unload cancels work, unknown-phase
  discharge never exceeds 800 W, normal-limit charging remains available while
  phase is unknown, detected-phase targets respect the matching cap, and stale
  P1 readings cause safe pause/idle. **Done
  when:** in the installed development integration, enabling control dispatches
  a fixture-backed bounded setpoint; pausing keeps monitoring and commands the
  battery to idle; setup/restart while control is off also commands idle;
  disabling/removing the config entry commands idle before unload; failed idle
  commands are reported; and restart does not restore an old active setpoint.

- [ ] **HME-07 — Finish user-facing entities and diagnostics.** Add plan,
  battery, expected-cost, and status entities plus actionable setup/runtime
  errors. Add options for Nord Pool config entry/area/currency and the separate
  import/export energy tax, VAT, and handling fee values. Add battery options
  for replacement investment, usable capacity, RTE, cycle life, and EOL SOH,
  with the calculated wear rate and assumptions visible.
  Support optional charge/discharge efficiency-versus-power data and show the
  measurement basis and conditions; keep scalar RTE available as a documented
  fallback when no battery-specific curve is known. Expose configured minimum
  mode dwell time and switching hysteresis with safe, validated defaults.
  Expose L1/L2/L3 readings, detected/unknown phase, configured phase caps, and
  the reason and time for phase detection or invalidation.
  Explain the recorded aggregate consumption source and how Home Assistant
  history is used to estimate future household load.
  Explain the optional Open-Meteo location, PV system settings, and
  forecast-resolution handling. Ensure logs and diagnostics redact connection
  secrets. **Done when:** entity states, units, calculation inputs, and error
  messages match the contract in tests and in the installed development
  integration, including recovery after valid data returns.

- [ ] **HME-08 — Verify the install and publish the operating guide.** Update
  HACS/repository metadata and document Zendure setup, the Nord Pool action
  limitations and config-entry/area/currency setup, tax/VAT/handling-fee
  adjustment settings, Open-Meteo PV forecasting and required system settings,
  history-derived household-load forecasting, source entity formats, setup,
  pause, recovery, degradation-cost calculator inputs/assumptions, and
  known device limits, HomeWizard P1 entity selection, passive phase detection,
  per-phase caps, and the 800 W interim discharge rule. **Done when:** a clean
  Home Assistant instance installs Wattomaton from the HACS custom repository,
  adds it through the UI, completes the simulated end-to-end scenario including
  phase detection/change and interim unknown-phase limits, and passes
  disable/re-enable/restart checks. Record the Home Assistant version
  and evidence. Separately record the real-battery validation before describing
  the selected adapter as hardware-validated.

### Repeatable Home Assistant validation

For UI checks, use the repository's `.devcontainer` and its Home Assistant
version pinned in `requirements.txt` (`homeassistant==2026.12.2`). The dev
container bind-mounts `custom_components` into the Home Assistant config. Follow
the **Development** section of `README.md` to start Home Assistant and open
`http://localhost:8123`; use the dev instance, not a household production
instance, for fixture and failure-injection checks.

For each step that changes integration behavior:

1. Run `.venv/bin/python -m pytest` and resolve failures before the UI check.
2. Restart the dev Home Assistant instance so the mounted integration reloads.
3. Use **Settings > Devices & services > Add integration > Wattomaton** to
   configure or reconfigure the test scenario. Use the test-only simulator and
   fixed fixtures for checks that must not send commands to real equipment.
4. Verify the step's visible state in the UI and inspect
   `config/home-assistant.log` for setup errors. Check the simulator's recorded
   commands when verifying dispatch; a visible plan alone does not prove a
   command was sent or bounded.
5. Record the result in the evidence log below. Include failures and fixes,
   not credentials or private sensor data.

The final HME-08 check is a separate clean-instance installation through HACS.
The development bind mount proves local loading and UI behavior; it does not
prove that HACS metadata or packaged files are correct.

### Evidence log

Add one row when a step first passes and append a new row when a completed step
is revalidated after a relevant change. Use a commit SHA, PR link, or branch and
changed file list if work is not committed yet. Record the tested Home
Assistant version and the exact command/UI checks so another session can
repeat them.

| Step | Date (UTC) | Revision | Automated checks | Home Assistant version and UI result | Notes |
| --- | --- | --- | --- | --- | --- |
| HME-01 | 2026-12-24 | Uncommitted worktree: plan, data contract, sanitized fixture, fixture regression test | `pytest -q tests/test_hme01_contract_fixtures.py` — 4 passed; `git diff --check` passed | Not applicable; contract and fixture stage | Read-only ZDA2601 report and ZenSDK SOC scale documented. Settable command mappings remain for HME-05 hardware verification. |
| HME-02 | 2026-12-26 | Uncommitted worktree: config flow/lifecycle, dev-only simulator, tests, devcontainer mount, README | `./.venv/bin/python -m pytest -q` — 9 passed; `git diff --check` passed | Home Assistant 2026.12.2. Authenticated config-entry flow handlers included Wattomaton; added an entry beside the simulator; restarted HA and confirmed both entries loaded with four P1/battery sensor readings; removed Wattomaton and confirmed no entries remained. | The restart service stopped the foreground dev process, so it was relaunched with `./.venv/bin/hass --config config`. No Wattomaton setup/unload errors were found. Initial local auth-flow retries left authentication warnings in the HA log. |

## MVP acceptance criteria

- A user can install the integration through HACS, add it from the Home
  Assistant UI, and configure the required data and a Zendure SolarFlow 3000
  Mix AC+ (ZDA2601) battery.
- A valid full-day input produces a feasible 24-hour schedule and visible
  expected-cost and status entities.
- The planner accounts for buy price, sell price, PV, aggregate load, battery
  efficiency (using power-dependent charge/discharge data when available and
  an explicit scalar-RTE fallback otherwise), power limits, state-of-charge
  bounds, and degradation cost. Low-power efficiency assumptions and their
  measurement basis are visible.
- A user can select the Nord Pool config entry, market area, and currency, then
  configure separate import/export energy tax, VAT, and handling fee values.
  Wattomaton converts the action's currency/MWh prices to currency/kWh and
  exposes the resulting effective rates.
- The planner uses HomeWizard P1 L1/L2/L3 readings and user-configured
  per-phase import/export caps after passively detecting the battery's phase.
  While phase is unknown, battery discharge is limited to 800 W and charging
  remains bounded by the battery's normal limits. Missing or stale P1 phase
  readings pause control and request idle.
- The user can enter battery-specific replacement investment, capacity, RTE,
  cycle-life, and EOL SOH inputs; Wattomaton calculates and displays wear cost
  per delivered AC kWh with its assumptions.
- No future-load forecast entity is required. Wattomaton derives the forecast
  from at least 14 days of recorded total household consumption, using a
  weekday/time profile from up to 28 days; if only hourly statistics are
  available, the quarter-hour estimate is labelled as hourly-resolution.
- Insufficient or missing household-load history leaves control waiting or
  paused instead of triggering speculative grid charging.
- Missing calculator inputs are visible and do not silently become zero; an
  explicit user override is recorded and applied consistently.
- Automatic control is off until explicitly enabled. Turning it off requests
  zero charge/discharge power, prevents later schedule dispatch, and leaves
  telemetry available; enabling it requires fresh valid input and a newly
  computed plan.
- Planner hysteresis and minimum mode dwell time prevent rapid charge/idle/
  discharge switching during ordinary replans; safety pauses and explicit
  pause/disable/unload actions can request idle immediately.
- Pausing control or disabling/unloading the config entry requests zero
  charge/discharge power before stopping scheduled dispatch. Failure to confirm
  idle is visible to the user.
- Missing, stale, malformed, or contradictory inputs never produce an
  out-of-bounds command. The user can see why control is paused.
- Restarting Home Assistant does not enable control unexpectedly or restore a
  stale plan as an active setpoint.
- Tests cover planner constraints and objective, input validation, config
  flow, pause/resume, idle-on-pause/unload, entry unload, and adapter command
  bounds, phase inference, phase changes, per-phase cap enforcement, and
  unknown-phase interim limits. The simulated battery and controllable P1
  fixtures are available from HME-02 for routine Home Assistant regression
  checks; hardware validation is required for the first adapter.

## Known decisions before implementation

- The SolarFlow 3000 Mix AC+ (ZDA2601) is the selected first model. Its exact
  product identity was confirmed by a read-only local status report on
  2026-12-24. The raw pack firmware identifier was 4147; its semantic release
  string remains undecoded. The Chinese SDK property reference confirms SOC
  values are tenths of a percentage point, matching the observed 10% minimum
  SOC reserve. The local report endpoint responds, but write/property command
  compatibility remains unverified.
- Phase detection remains unknown until repeated, unambiguous power evidence
  is observed. HME-01 freezes the evidence/confidence rules, and HME-05
  validates them against real battery and HomeWizard P1 readings. No active
  calibration power command is used.

The SOC reserve default is the value exposed by the Zendure battery entity.
HME-01 freezes the Nord Pool spot-price conversion and explicit import/export
adjustments. HME-05 records tested Zendure firmware and verifies model-specific
local properties and limits before claiming hardware support.
