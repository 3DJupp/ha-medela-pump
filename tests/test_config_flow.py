"""Options flow."""

from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.medela_pump.const import (
    CONF_IDLE_TIMEOUT,
    CONF_PARK_TIMEOUT,
    DOMAIN,
)


async def test_options_flow(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="AA:BB:CC:DD:EE:FF",
        data={CONF_ADDRESS: "AA:BB:CC:DD:EE:FF"},
    )
    entry.add_to_hass(hass)
    # The options flow loads the integration's dependencies; pretend the
    # Bluetooth stack is up instead of starting it (no sockets in tests).
    hass.config.components.update({"bluetooth", "bluetooth_adapters"})

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_IDLE_TIMEOUT: 5.0, CONF_PARK_TIMEOUT: 0}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_IDLE_TIMEOUT: 5, CONF_PARK_TIMEOUT: 0}


async def test_integration_and_platforms_load(hass: HomeAssistant) -> None:
    from homeassistant.loader import async_get_integration

    integration = await async_get_integration(hass, DOMAIN)
    assert integration.version  # manifest version is set
    for platform in ("binary_sensor", "button", "sensor"):
        integration.get_platform(platform)
