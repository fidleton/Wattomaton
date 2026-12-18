"""Document the minimum Home Assistant integration setup contract."""

from custom_components.wattomaton import async_setup


async def test_integration_setup_fixture(hass):
    """One trivial setup proves that the Home Assistant fixture is usable."""
    assert await async_setup(hass, {}) is True
