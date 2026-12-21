# Wattomaton EMS implementation plan

This document is the implementation checklist and handoff point for the
Wattomaton Home Assistant energy-management system (EMS). Update it as work
lands so a later contributor can see what is complete, what was verified, and
what to do next.

## Goal

Create a Home Assistant integration that plans battery charge and discharge
against day-ahead electricity prices, household-load forecasts, and PV
forecasts. It should maximize estimated net energy profit while respecting
battery and grid limits, execute the near-term plan autonomously when enabled,
and provide a dedicated dashboard that explains the plan graphically and in
text.

## Minimum required inputs

All time-series inputs must cover the same planning horizon and be alignable to
the same market intervals. Normalize timestamps internally to UTC; display
times in Home Assistant's configured local timezone.

| Input | Minimum information | Purpose |
|---|---|---|
| Day-ahead prices | Price and timestamp for each interval, interval duration, currency, and timezone | Determines when energy is valuable |
| Import/export pricing | Effective cost to import and compensation for export per interval, or enough tariff data to calculate each | Avoids treating wholesale price as the household's actual buy/sell price |
| Household-load forecast | Expected household consumption in kWh per interval, excluding battery charging | Estimates energy needed by the home |
| PV forecast | Expected PV generation in kWh per interval, on a consistent AC-side basis | Estimates energy available from solar |
| Battery state | Current state of charge (SoC) and usable capacity in kWh | Establishes the initial optimization state |
| Battery limits | Minimum/maximum SoC, maximum charge/discharge power, and charge/discharge efficiency | Keeps the schedule physically feasible |
| Battery controls | Writable charge/discharge power or mode, plus live SoC and battery-power feedback | Executes and verifies the plan |
| Grid limit | One maximum grid power limit applied equally to import and export; live grid-power feedback is strongly recommended | Prevents exceeding the connection limit and verifies behavior |
| Operating settings | SoC reserve/end target, local timezone, and a policy for stale or missing inputs | Avoids undesirable depletion and unsafe operation |

Battery degradation cost per kWh of throughput is optional for operation but
recommended for a net-profit objective. Report gross arbitrage and degradation
cost separately when the degradation estimate is unknown. A terminal SoC
target or value is needed so the optimizer does not make an artificially
profitable plan by emptying the battery at the end of its horizon.

## Planning method

Use rolling-horizon optimization. For every interval, choose charge power,
discharge power, grid import/export, and projected SoC. Maximize:

```text
sum(interval duration * (export price * exported energy
                         - import price * imported energy))
- estimated battery degradation cost
```

Subject to:

- SoC transitions account for charge/discharge efficiency.
- SoC stays within configured minimum and maximum values.
- Charge/discharge power and grid import/export stay within limits.
- Charging and discharging do not happen simultaneously.
- The final SoC meets the configured reserve/target.

Recalculate when new day-ahead prices arrive and periodically or when
material inputs change. Execute only the current/near-term setpoint, then use
updated SoC and forecasts on the next calculation. Before selecting a solver,
verify it can be installed and supported in Home Assistant's target
environments; record the choice and its trade-offs here.

## Progress tracker

Each checkbox is a small, independently verifiable task. Mark it `[x]` only
after its verification succeeds. If a task is blocked, leave it unchecked and
record the reason in the handoff log. For every code change, add or update the
focused regression test first, run it to observe the expected failure, then
implement the smallest change that makes it pass.

**Current state:** Tasks **1.1–1.4** are complete, and 2.1 source-selection
tests are written. Continue at **2.2** to implement the tested flow.

### 1. Test foundation and behavior contract

- [x] **1.1** Inspect the repository's available Python/test tooling and record
  the focused test command. Verify by running the existing test command or
  confirming that no test suite exists yet.

  **Tooling record:** `.venv/bin/python` is Python 3.14.10.
  `python -m pytest --version` reports that pytest is not installed, and there
  are no tracked test files or test-runner configuration. The future focused
  test command is `.venv/bin/python -m pytest -q tests/test_<module>.py`;
  task 1.2 will add the pytest/Home Assistant fixture dependencies and the
  smallest test layout needed to make it runnable.
- [x] **1.2** Add the smallest test layout and Home Assistant test fixture
  needed for this integration. Verify one trivial fixture/setup test passes.

  **Test foundation:** `pytest.ini` enables asyncio mode and the integrated
  `pytest-homeassistant` plugin, and `tests/conftest.py` documents that the
  package supplies fixtures automatically. `tests/test_wattomaton.py` verifies
  the `hass` fixture and placeholder integration setup. The repository pins
  `homeassistant==2026.12.2` and `pytest-homeassistant==2026.12.2` together;
  the obsolete overlapping `pytest-homeassistant-custom-component` package is
  not used.
- [x] **1.3** Add a test describing one aligned interval record: timestamp,
  duration, import/export prices, load, and PV with units. Verify the test
  exposes the expected fields and rejects ambiguous units.

  **Interval contract:** `IntervalRecord` is immutable. It carries a start
  timestamp, `timedelta` duration, import/export prices per kWh, their currency,
  and household-load/PV energy in kWh. Unit-bearing names prevent accidental
  construction with ambiguous aliases such as `load` or `import_price`.
  Normalization and timestamp validation remain in section 3.
- [x] **1.4** Add two-interval arbitrage examples for exporting energy and
  covering high-price household load after charging at low import prices.
  Verify the expected charge-then-discharge result is stated by a failing
  planner test before implementing the planner.

  **Planner behavior contract:** `tests/test_planner.py` covers two one-hour
  cycles with a 1 kWh battery, 1 kW charge/discharge limits, 100% efficiency,
  and a zero-kWh terminal target. In the export case, charging at €0.10/kWh
  and exporting at €0.40/kWh earns €0.30. In the household-load case, charging
  at €0.10/kWh avoids importing 1 kWh at €0.50/kWh, earning €0.40; the battery
  serves the load, rather than exporting that energy. Both tests currently
  assert battery dispatch, grid import/export, and estimated profit. They
  currently fail because the planner is not implemented; this is intentional
  until the optimizer work in section 5.

### 2. Configuration flow

- [x] **2.1** Add config-flow tests for selecting the Zonneplan quarter-hourly
  API source,
  HomeWizard P1 local API address, and direct Open-Meteo PV forecast provider.
  Verify missing required selections are rejected.

  **Selected sources:** day-ahead prices from Zonneplan's
  `/api/consumer-prices/charts/electricity-quarter-hourly` API, household-load
  input read from the HomeWizard P1's local `/api/v1/data` endpoint, and PV
  forecast by calling the Open-Meteo API directly. Zonneplan's
  `price_tax_included` value includes tax, handling fee, and VAT, and is used
  for import pricing; `price_tax_excluded` is the distinct export-compensation
  value. HomeWizard's
  endpoint exposes recent measurements; P1 telegrams update every second,
  unlike the default HA entity refresh interval of five seconds. The API's
  `active_power_w` is signed grid power: positive means import and negative
  means export. It is not by itself gross household load when PV/battery power
  is flowing. Open-Meteo site/PV-system parameters and this power measurement's
  role need to be accounted for before data normalization. See the
  [HomeWizard API documentation](https://api-documentation.homewizard.com/docs/v1/measurement/)
  and [Zonneplan quarter-hourly prices API](https://app-api.zonneplan.nl/api/consumer-prices/charts/electricity-quarter-hourly).
- [x] **2.2** Add only those source selectors and persist the Zonneplan price
  provider, HomeWizard P1 IP address, and Open-Meteo provider selection. Verify
  the submitted values are stored in the config entry.
- [x] **2.3** Add tests in the post-setup battery-add flow for battery capacity,
  SoC range, power limits, and
  efficiency settings. Verify invalid ranges and non-numeric values fail.
  **Battery setting contract:** capacity and power limits are positive; minimum
  and maximum SoC are percentages in the inclusive 0-100 range, with minimum
  strictly below maximum; charge and discharge efficiencies are fractions in
  the exclusive 0-1 and inclusive 1 range. 
- [x] **2.4** Add one shared maximum grid-power setting to the initial config
  flow; apply it equally to import and export, with no separate export-enable
  setting. 
- [x] **2.5** Add a test that Zonneplan tax-included import pricing, separate
  export compensation meaning, and local timezone configuration are retained.
  Verify a saved entry preserves these values.
- [ ] **2.6** Move the initial config setting to a settings tab on the dashboard for this integration.  
 So that no initial configuration has to be done when installing the integration
- [ ] **2.7** Add a user-triggered, provider-neutral battery-add flow to a devices tab  
 on the dashboard of this integration.  
  Let users select a supported battery provider/model, then delegate
  discovery, connection, device capabilities, and control to a provider-specific
  adapter behind a shared battery interface used by the planner. Implement the
  Zendure SolarFlow 3000 Mix AC+ through the
  [ZenSDK local API](https://github.com/Zendure/zenSDK) as the first adapter.
  Persist provider/model and per-battery capacity, minimum/maximum SoC,
  charge/discharge power limits, and efficiencies; validate shared constraints
  plus provider-specific hardware limits, then register each battery as a Home
  Assistant device. Adding another supported battery API should require a new
  adapter, not changes to the planner. Verify the initial configuration and a
  battery's settings can each be saved and loaded.



### 3. Input normalization and validation

- [ ] **3.1** Add tests for converting one valid source interval into the
  documented internal units. Verify timestamp, kWh, kW, and price values.
- [ ] **3.2** Implement normalization for a single valid interval. Verify the
  focused test from 3.1 passes.
- [ ] **3.3** Add tests for sorting intervals, duplicate timestamps, and a
  missing interval. Verify invalid or incomplete sequences are identified.
- [ ] **3.4** Implement ordering and sequence validation. Verify tests from
  3.3 pass without silently filling missing values.
- [ ] **3.5** Add tests for timezone conversion, including one daylight-saving
  transition. Verify distinct UTC intervals remain distinct.
- [ ] **3.6** Implement timestamp normalization to UTC and local-time display
  conversion. Verify tests from 3.5 pass.
- [ ] **3.7** Add tests for stale/unavailable values, NaN/infinity, and
  impossible negative forecasts. Verify each produces a clear validation
  result rather than a plan.
- [ ] **3.8** Implement those input guards. Verify tests from 3.7 pass and the
  error identifies the invalid input.

### 4. Data coordinator

- [ ] **4.1** Add a test that the coordinator reads the configured source
  entities and makes one normalized snapshot. Verify the snapshot matches the
  source values.
- [ ] **4.2** Implement that initial coordinator refresh. Verify test 4.1
  passes.
- [ ] **4.3** Add tests for a source becoming unavailable and later recovering.
  Verify availability and last-successful-update state change as expected.
- [ ] **4.4** Implement refresh/error state handling. Verify tests from 4.3
  pass and errors remain visible to the integration.

### 5. Optimizer

- [ ] **5.1** Compare solver options for Home Assistant's supported install
  environments. Record the selected solver, installation impact, and reason
  here before adding a dependency.
- [ ] **5.2** Add a test for one interval with no battery action. Verify grid
  import/export matches household load minus PV.
- [ ] **5.3** Implement the no-battery energy balance. Verify test 5.2 passes.
- [ ] **5.4** Add a test that charging is preferred in a sufficiently cheap
  interval and discharging in a sufficiently valuable interval. Verify the
  schedule's direction and expected profit.
- [ ] **5.5** Implement the basic price-arbitrage objective. Verify test 5.4
  passes.
- [ ] **5.6** Add tests for charge/discharge efficiency and the SoC transition.
  Verify energy losses appear in the next interval's SoC.
- [ ] **5.7** Implement the SoC transition. Verify tests from 5.6 pass.
- [ ] **5.8** Add tests for minimum/maximum SoC, charge/discharge power, and
  grid import/export limits. Verify no planned value exceeds a configured
  limit.
- [ ] **5.9** Implement those limits. Verify tests from 5.8 pass.
- [ ] **5.10** Add tests for terminal reserve and preventing simultaneous
  charging/discharging. Verify an infeasible reserve is reported, not silently
  ignored.
- [ ] **5.11** Implement terminal reserve and mutually exclusive battery
  actions. Verify tests from 5.10 pass.
- [ ] **5.12** Add a test for optional degradation cost. Verify a marginal
  cycle is skipped when its expected gain is below its configured wear cost.
- [ ] **5.13** Implement degradation cost and separate gross/net result
  reporting. Verify test 5.12 passes.

### 6. Replanning and execution

- [ ] **6.1** Add a test showing a changed SoC or forecast changes the next
  plan. Verify the planner uses the new snapshot rather than cached inputs.
- [ ] **6.2** Implement plan generation from the latest normalized snapshot.
  Verify test 6.1 passes.
- [ ] **6.3** Add a test that missing/stale critical inputs block execution.
  Verify no control command is sent.
- [ ] **6.4** Implement the execution guard for unavailable or stale inputs.
  Verify test 6.3 passes and the reason is exposed.
- [ ] **6.5** Add a test that only the current/near-term plan step is sent.
  Verify future steps are not issued early.
- [ ] **6.6** Implement periodic/event-driven replanning and near-term dispatch.
  Verify tests from 6.1 and 6.5 pass.
- [ ] **6.7** Add a test for a rejected battery command. Verify the plan is not
  reported as successfully executed.
- [ ] **6.8** Implement command error reporting and recovery on the next
  successful refresh. Verify test 6.7 passes.

### 7. EMS enable/disable and safety

- [ ] **7.1** Decide and document the device-independent meaning of OFF: stop
  EMS commands and request a supported neutral/automatic mode only when the
  selected battery integration exposes one. Verify this policy is explicit.
- [ ] **7.2** Add tests that OFF prevents new EMS commands and ON permits
  dispatch only after valid inputs are available.
- [ ] **7.3** Implement the EMS switch entity and connect it to the policy from
  7.1. Verify tests from 7.2 pass.
- [ ] **7.4** Add a test for Home Assistant restart with EMS enabled. Verify
  startup does not dispatch until fresh inputs and a valid plan exist.
- [ ] **7.5** Implement safe startup/recovery behavior. Verify test 7.4 passes.

### 8. Plan and status entities

- [ ] **8.1** Add tests for one plan-status sensor and its units/availability.
  Verify its state is correct for a valid plan and unavailable for no plan.
- [ ] **8.2** Implement basic plan status and next-action entities. Verify
  test 8.1 passes.
- [ ] **8.3** Add tests for estimated gross profit, degradation cost, net
  profit, and plan update time. Verify units and timestamps are correct.
- [ ] **8.4** Implement those sensors and expose the interval plan in a stable
  data format. Verify tests from 8.3 pass.

### 9. Dedicated dashboard

- [ ] **9.1** Verify the supported Home Assistant approach for an
  integration-provided dashboard/panel and record how its frontend assets are
  loaded. Prefer no external custom Lovelace cards.
- [ ] **9.2** Define and test the dashboard data shape for timestamps, prices,
  load, PV, charge/discharge, and projected SoC. Verify every series uses
  matching intervals.
- [ ] **9.3** Implement a minimal dedicated panel that loads in Home Assistant.
  Verify it opens and displays a no-plan state.
- [ ] **9.4** Add the graph for prices, forecasts, battery action, and SoC.
  Verify it renders a fixture plan with aligned timestamps.
- [ ] **9.5** Add textual next-action reasoning, estimated results, update time,
  and freshness/error messages. Verify each field appears for the fixture.
- [ ] **9.6** Add the EMS ON/OFF control to the panel. Verify it reflects the
  switch entity and changes its state when clicked.
- [ ] **9.7** Manually verify the panel with Home Assistant running: no-plan,
  valid-plan, stale-input, and EMS-off states. Record the result and any
  browser console errors.

### 10. End-to-end verification and documentation

- [ ] **10.1** Add a deterministic multi-interval simulation covering price,
  load, PV, battery, and grid limits. Verify the output is feasible.
- [ ] **10.2** Run focused tests for every changed area. Record exact commands
  and results in the handoff log.
- [ ] **10.3** Run the integration in the development Home Assistant instance.
  Verify setup, reload, dashboard, enable/disable, and clean unload.
- [ ] **10.4** Document setup, source entity formats, units, solver, safety
  behavior, limitations, and manual override. Verify the instructions match
  the implemented configuration and UI.
- [ ] **10.5** Review the entire checklist and update the handoff log with
  completed tasks, outstanding blockers, and the next task.

## Dashboard expectations

The dashboard must be available as a Wattomaton-specific Home Assistant
dashboard/panel, not only as a collection of entities. It should include:

- A time-aligned graph of effective import/export prices, forecast household
  load and PV, planned battery charge/discharge, and projected SoC.
- A textual summary of the next action and why it was chosen, projected
  imports/exports, estimated profit/cost, last plan update, and input freshness.
- An obvious EMS ON/OFF control and visible error/unavailable status.
- No control that bypasses the planner other than the explicit enable switch.

During implementation, verify the supported Home Assistant frontend approach
for an integration-provided panel and use a solution that does not require
unlisted custom Lovelace cards. Keep graph and explanation data driven by the
same plan object exposed to the integration.

## Safety and failure behavior to settle

- When disabled, stop issuing EMS setpoints and leave the battery in a
  documented, device-appropriate neutral/automatic state; do not assume every
  inverter uses the same meaning for zero power.
- When a required price, forecast, battery reading, or control is stale or
  unavailable, do not execute a newly calculated plan. Surface the reason and
  preserve the device's own BMS/inverter protections.
- Log/report command failures rather than showing a successful plan execution
  when the device did not accept the command.
- Make all power/energy units and charge/discharge sign conventions explicit
  at the integration boundary.

## Handoff notes for future sessions

Before continuing:

1. Read `AGENTS.md` and this document.
2. Check the worktree and inspect existing tests/code; do not overwrite
   unrelated or uncommitted changes.
3. Pick the earliest incomplete tracker item unless a recorded blocker changes
   the order. Write regression tests before implementation changes.
4. After work, update the tracker statuses and append a handoff entry below
   with what changed, verification commands/results, and the next concrete
   task. Do not mark work done based only on code being written.

### Handoff log

| Date | Completed/changed | Verification | Next task or blocker |
|---|---|---|---|
| 2026-12-18 | Initial requirements and staged plan recorded. No EMS implementation work has been completed yet. | Repository inspection: integration setup and config flow are placeholders; no tracked tests were found. | Start tracker item 1: define contracts and add focused tests. |
| 2026-12-18 | Expanded the roadmap into small checkbox tasks with local verification criteria. No implementation tasks are complete. | Manual review; checked for trailing whitespace (documentation-only change). | Start task 1.1: inspect available test tooling and record the focused test command. |
| 2026-12-19 | Completed task 1.4: added a failing two-interval arbitrage test contract without implementing the planner. | `.venv/bin/python -m pytest -q tests/test_planner.py` -> 1 failed as expected: `custom_components.wattomaton.planner` does not exist. The test specifies charge then discharge at 1 kW with expected profit €0.30. | Continue at task 2.1. The planner test remains intentionally failing until the optimizer is implemented in section 5. |
| 2026-12-19 | Expanded task 1.4 to cover both export arbitrage and avoiding high-price household imports, with expected grid flows. | Parameterized cases specify either 1 kWh export for €0.30 profit or zero export while covering 1 kWh household load for €0.40 savings. The contract test remains expected to fail until the planner exists. | Continue at task 2.1; implement both cases during section 5. |
| 2026-12-19 | Completed task 1.3: defined the immutable interval record and added contract tests for aligned fields and explicit units. | Test-first check: `.venv/bin/python -m pytest -q tests/test_models.py` failed during collection because the model did not exist; after implementation the same command -> 2 passed. `git diff --check` passed. | Start task 1.4: add the two-interval arbitrage example as a failing planner test. |
| 2026-12-18 | Completed task 1.1: documented the available Python/test tooling and confirmed that no test suite exists yet. | `.venv/bin/python --version` -> Python 3.14.10; `.venv/bin/python -m pytest --version` -> No module named pytest; repository search found no tracked test files or test configuration. | Start task 1.2: add the smallest test layout and Home Assistant fixture; verify one trivial setup test passes. |
| 2026-12-18 | Completed task 1.2: added pytest configuration, integrated Home Assistant fixtures, and one setup test. | `.venv/bin/python -m pytest -q tests/test_wattomaton.py` -> 1 passed; dependencies aligned at Home Assistant and pytest-homeassistant 2026.12.2. | Start task 1.3: add an aligned interval contract test with units and ambiguous-unit rejection. |
| 2026-12-19 | Updated the HomeWizard P1 notes with its `active_power_w` sign convention: positive is import, negative is export. | User confirmed the sign convention; official API documentation lists `active_power_w` as the active usage measurement. | Preserve this sign when implementing input normalization; continue at task 2.2. |
| 2026-12-19 | Updated the price-source contract to use Zonneplan's direct quarter-hourly API rather than a HA price entity. | The endpoint response provides interval start/end timestamps and separate `price_tax_included`/`price_tax_excluded` amounts; user confirmed the tax-included value includes tax, handling fee, and VAT. `price_tax_excluded` is the export-compensation value. | Persist the Zonneplan provider choice in task 2.2 and normalize its interval amounts in section 3. |
