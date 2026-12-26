"""Regression tests for the development-only Nord Pool startup bootstrap."""

import pytest

from scripts.run_home_assistant import async_ensure_nordpool_entry


class FakeFlowManager:
    """Record the same two config-flow calls the dev runner makes to HA."""

    def __init__(self) -> None:
        self.init_calls: list[tuple[str, dict]] = []
        self.configure_calls: list[tuple[str, dict]] = []

    async def async_init(self, domain: str, *, context: dict) -> dict:
        """Return the expected first-step form result."""
        self.init_calls.append((domain, context))
        return {"type": "form", "step_id": "user", "flow_id": "flow-1"}

    async def async_configure(self, flow_id: str, data: dict) -> dict:
        """Accept the setup data as the real Nord Pool flow does on success."""
        self.configure_calls.append((flow_id, data))
        return {"type": "create_entry", "title": "Nord Pool"}


class FakeConfigEntries:
    """Expose the config-entry and flow-manager methods used by the bootstrap."""

    def __init__(self, entries: list[object] | None = None) -> None:
        self.entries = entries or []
        self.flow = FakeFlowManager()

    def async_entries(self, domain: str) -> list[object]:
        """Return configured entries for the requested integration."""
        assert domain == "nordpool"
        return self.entries


class FakeHass:
    """Supply only the Home Assistant config-entry API needed by the helper."""

    def __init__(self, entries: list[object] | None = None) -> None:
        self.config_entries = FakeConfigEntries(entries)


@pytest.mark.asyncio
async def test_bootstrap_creates_nordpool_entry_with_dev_market() -> None:
    """A missing entry is added through the normal Nord Pool config flow."""
    hass = FakeHass()

    await async_ensure_nordpool_entry(hass, area="NL", currency="EUR")

    assert hass.config_entries.flow.init_calls == [
        ("nordpool", {"source": "user"})
    ]
    assert hass.config_entries.flow.configure_calls == [
        ("flow-1", {"areas": ["NL"], "currency": "EUR"})
    ]


@pytest.mark.asyncio
async def test_bootstrap_preserves_existing_nordpool_entry() -> None:
    """An existing user-configured market is never overwritten at startup."""
    hass = FakeHass(entries=[object()])

    await async_ensure_nordpool_entry(hass, area="NL", currency="EUR")

    assert hass.config_entries.flow.init_calls == []
    assert hass.config_entries.flow.configure_calls == []
