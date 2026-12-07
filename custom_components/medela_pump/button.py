"""Button platform for Medela pump."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MedelaConfigEntry
from .device import MedelaPumpDevice
from .entity import MedelaEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MedelaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([MedelaConnectButton(entry.runtime_data)])


class MedelaConnectButton(MedelaEntity, ButtonEntity):
    """Connect now, even while the integration leaves an idle pump alone."""

    _attr_translation_key = "connect"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, device: MedelaPumpDevice) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.address}_connect"

    @property
    def available(self) -> bool:
        return True

    async def async_press(self) -> None:
        self._device.unpark()
        await self._device.async_connect()
