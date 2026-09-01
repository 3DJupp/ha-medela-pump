"""Base entity for Medela pump."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .device import MedelaPumpDevice
from .parser import MedelaPumpState


class MedelaEntity(Entity):
    """Base class wiring an entity to the pump's push callbacks."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, device: MedelaPumpDevice) -> None:
        self._device = device
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, device.address)},
            identifiers={(DOMAIN, device.address)},
            manufacturer="Medela",
            name=device.name,
            model=device.device_info.get("model"),
            sw_version=device.device_info.get("software") or device.device_info.get("firmware"),
            hw_version=device.device_info.get("hardware"),
            serial_number=device.device_info.get("serial"),
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._device.register_callback(self._handle_update))

    @callback
    def _handle_update(self, _state: MedelaPumpState) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self._device.available
