# Wattomaton

Wattomaton is a custom Home Assistant integration for planning and steering
home batteries. It is distributed through the Home Assistant Community Store
(HACS), and is not part of Home Assistant Core.

## Installation

In HACS, add `fidleton/Wattomaton` as a custom repository of type **Integration**.
Install Wattomaton, restart Home Assistant, then add it from
**Settings > Devices & services > Add integration**.

## Adding Wattomaton

Open **Settings > Devices & services > Add integration**, search for
**Wattomaton**, and add it. Setup collects the Nord Pool entry/area/currency,
whole-house consumption history and battery AC power entity IDs, the
HomeWizard L1/L2/L3 power entities, separate import/export tariff terms, and
per-phase import/export caps. Select a Home Assistant PV forecast entity or
provide the PV capacity, panel geometry, and loss assumptions for Open-Meteo.
Source IDs are stored for the input-validation stage; setup does not connect
to or write to a battery.

After setup, Wattomaton exposes the selected battery AC power and HomeWizard
L1/L2/L3 readings, a passively detected battery phase, a household-load
forecast derived from Recorder history, and an input status sensor. Missing,
stale, invalid, or insufficient telemetry/history remains unavailable with a
visible reason. Market-price and PV runtime refresh and battery control are
still in progress.

## Development

Open this repository in the `.devcontainer` with Visual Studio Code and
reopen it in the container. Home Assistant is installed when the container is
created. Run the **Home Assistant: Run** task from **Terminal > Run Task** to
start it in a terminal. Press Ctrl+C in that terminal to shut it down cleanly.
Open `http://localhost:8123` while it is running; logs are written to
`config/home-assistant.log`.

Run Pyright from the workspace with `./.venv/bin/pyright` to check Python
types. The devcontainer installs it with the other development dependencies.

The development config mounts `custom_components` into Home Assistant's
`config/custom_components` directory.

The dev container also mounts the separate `dev_custom_components` simulator
as **Wattomaton Development Simulator**. Rebuild or reopen the dev container
after first adding the simulator, then restart Home Assistant. Add the
simulator from **Settings > Devices & services > Add integration**. It creates
four read-only power sensors and four matching number controls for the
simulated battery and P1 phases. Changing a number control changes only its
local test sensor; no battery or other device API is contacted. This simulator
is not included in the HACS integration.
