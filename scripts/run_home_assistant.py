"""Run the development Home Assistant instance with a Nord Pool entry ready."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys
from typing import Any

from homeassistant import bootstrap, runner
from homeassistant.core import HomeAssistant


LOGGER = logging.getLogger("wattomaton.dev_bootstrap")


async def async_ensure_nordpool_entry(
    hass: HomeAssistant, *, area: str, currency: str
) -> None:
    """Create the dev Nord Pool entry once, through its normal config flow.

    Calling the integration's own flow keeps the stored entry shape and API
    validation aligned with the installed Home Assistant version. Existing
    entries are left intact so a developer's chosen market settings persist.
    """
    entries = hass.config_entries.async_entries("nordpool")
    if entries:
        LOGGER.info("Using existing Nord Pool configuration entry")
        return

    flow = await hass.config_entries.flow.async_init(
        "nordpool", context={"source": "user"}
    )
    if flow.get("type") != "form" or flow.get("step_id") != "user":
        raise RuntimeError("Nord Pool setup did not open its user configuration form")

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"areas": [area], "currency": currency}
    )
    if result.get("type") != "create_entry":
        errors: Any = result.get("errors", {})
        raise RuntimeError(
            "Nord Pool automatic setup failed; check the market area, currency, "
            f"and network access (flow result: {errors})"
        )
    LOGGER.info("Added Nord Pool development entry for %s / %s", area, currency)


def run(config_dir: Path, *, area: str, currency: str) -> int:
    """Provision Nord Pool after HA setup, then hand off to HA's normal runner."""
    config_dir = config_dir.resolve()
    original_setup = bootstrap.async_setup_hass

    async def setup_and_provision(runtime_config: runner.RuntimeConfig):
        """Create the entry before Home Assistant starts its normal run loop."""
        hass = await original_setup(runtime_config)
        if hass is not None:
            await async_ensure_nordpool_entry(hass, area=area, currency=currency)
        return hass

    # runner.setup_and_run_hass calls this module function at runtime; wrapping
    # it lets us use the standard HA CLI loop, lock, logging, and shutdown path.
    bootstrap.async_setup_hass = setup_and_provision
    try:
        with runner.ensure_single_execution(str(config_dir)) as lock:
            if lock.exit_code is not None:
                return lock.exit_code
            return runner.run(runner.RuntimeConfig(config_dir=str(config_dir)))
    finally:
        bootstrap.async_setup_hass = original_setup


def main() -> int:
    """Parse the dev task settings and launch Home Assistant."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config"))
    parser.add_argument("--area", default="NL")
    parser.add_argument("--currency", default="EUR")
    args = parser.parse_args()
    try:
        return run(args.config, area=args.area, currency=args.currency)
    except (RuntimeError, ValueError) as err:
        LOGGER.error("%s", err)
        return 1


if __name__ == "__main__":
    sys.exit(main())
