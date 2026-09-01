"""The Medela breast pump integration."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

from .const import CONF_FAMILY, DOMAIN, WATCHDOG_SECONDS
from .device import MedelaPumpDevice

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]

type MedelaConfigEntry = ConfigEntry[MedelaPumpDevice]


async def async_setup_entry(hass: HomeAssistant, entry: MedelaConfigEntry) -> bool:
    """Set up Medela pump from a config entry."""
    address: str = entry.data[CONF_ADDRESS]
    # The pump may be off/asleep right now; set up anyway and let the
    # advertisement callback + watchdog connect when it appears.
    ble_device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    device = MedelaPumpDevice(
        address,
        name=entry.title,
        ble_device=ble_device,
        family_hint=entry.data.get(CONF_FAMILY),
    )
    entry.runtime_data = device

    @callback
    def _async_persist_family() -> None:
        """Remember the discovered telemetry family so future setups while the
        pump is off still create the correct entity set."""
        if device.family != "unknown" and entry.data.get(CONF_FAMILY) != device.family:
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_FAMILY: device.family}
            )

    async def _async_connect() -> None:
        if await device.async_connect():
            _async_persist_family()

    @callback
    def _async_on_advertisement(
        service_info: BluetoothServiceInfoBleak, change: bluetooth.BluetoothChange
    ) -> None:
        """Refresh the BLE device handle and (re)connect when the pump is seen."""
        device.set_ble_device(service_info.device)
        if not device.connected:
            entry.async_create_background_task(
                hass, _async_connect(), name=f"medela_connect_{address}"
            )

    entry.async_on_unload(
        bluetooth.async_register_callback(
            hass,
            _async_on_advertisement,
            {"address": address, "connectable": True},
            BluetoothScanningMode.ACTIVE,
        )
    )

    was_available = device.available

    async def _async_watchdog(_now: datetime) -> None:
        """Reconnect without waiting for an advertisement, and flip entities
        unavailable when data goes stale (nothing else re-fires callbacks
        once notifications stop). Direct connects are gated on HA still
        seeing the address so we don't poll a powered-off pump forever."""
        nonlocal was_available
        present = bluetooth.async_address_present(hass, address, connectable=True)
        if present and not device.connected:
            fresh = bluetooth.async_ble_device_from_address(
                hass, address, connectable=True
            )
            if fresh is not None:
                device.set_ble_device(fresh)
        await device.async_watchdog(may_connect=present)
        if device.connected:
            _async_persist_family()
        if device.available != was_available:
            was_available = device.available
            device.notify_listeners()

    entry.async_on_unload(
        async_track_time_interval(
            hass, _async_watchdog, timedelta(seconds=WATCHDOG_SECONDS)
        )
    )

    # Attempt an initial connection; if the pump is asleep we stay set up and
    # connect when it next advertises.
    if ble_device is not None and await device.async_connect():
        _async_persist_family()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MedelaConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok
