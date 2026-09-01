"""Binary sensor platform for Medela pump."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MedelaConfigEntry
from .device import MedelaPumpDevice
from .entity import MedelaEntity
from .parser import MedelaPumpState


@dataclass(frozen=True, kw_only=True)
class MedelaBinaryDescription(BinarySensorEntityDescription):
    value_fn: Callable[[MedelaPumpState], bool | None]
    families: frozenset[str] = frozenset({"mdc", "sonata"})


BINARY_SENSORS: tuple[MedelaBinaryDescription, ...] = (
    MedelaBinaryDescription(
        key="running",
        translation_key="running",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda s: s.running,
    ),
    MedelaBinaryDescription(
        key="charging",
        translation_key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        value_fn=lambda s: s.charging,
    ),
    MedelaBinaryDescription(
        key="power_connected",
        translation_key="power_connected",
        device_class=BinarySensorDeviceClass.PLUG,
        entity_category=EntityCategory.DIAGNOSTIC,
        families=frozenset({"sonata"}),
        value_fn=lambda s: s.power_connected,
    ),
    MedelaBinaryDescription(
        key="air_leak",
        translation_key="air_leak",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        families=frozenset({"sonata"}),
        value_fn=lambda s: (s.alert == "air_leak") if s.alert is not None else None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MedelaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device = entry.runtime_data
    family = device.family
    async_add_entities(
        MedelaBinarySensor(device, desc)
        for desc in BINARY_SENSORS
        if family == "unknown" or family in desc.families
    )


class MedelaBinarySensor(MedelaEntity, BinarySensorEntity):
    entity_description: MedelaBinaryDescription

    def __init__(
        self, device: MedelaPumpDevice, description: MedelaBinaryDescription
    ) -> None:
        super().__init__(device)
        self.entity_description = description
        self._attr_unique_id = f"{device.address}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self._device.state)
