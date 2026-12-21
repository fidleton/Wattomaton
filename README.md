# Wattomaton

Wattomaton is a custom Home Assistant integration for planning and steering
home batteries. It is distributed through the Home Assistant Community Store
(HACS), and is not part of Home Assistant Core.

## Installation

In HACS, add `fidleton/Wattomaton` as a custom repository of type **Integration**.
Install Wattomaton, restart Home Assistant, then add it from
**Settings > Devices & services > Add integration**.

## Adding a battery

Open Wattomaton under **Settings > Devices & services**, choose **Configure**,
and submit the provider, model, local API address, and battery settings. The
integration verifies the device report, saves its settings, and registers the
battery in Home Assistant's device registry. Its provider adapter exposes
normalized status and power-control methods for Wattomaton's planner.

## Development

Open this repository in the `.devcontainer` with Visual Studio Code and
reopen it in the container. Home Assistant is installed when the container is
created. Run the **Home Assistant: Run** task from **Terminal > Run Task** to
start it in a terminal. Press Ctrl+C in that terminal to shut it down cleanly.
Open `http://localhost:8123` while it is running; logs are written to
`config/home-assistant.log`.

The development config mounts `custom_components` into Home Assistant's
`config/custom_components` directory.
