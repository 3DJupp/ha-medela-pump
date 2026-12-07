"""Sensor platform for Medela pump."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MedelaConfigEntry
from .const import (
    ALERT_MAP,
    ALL_SESSION_STATES,
    CONNECTION_STATES,
    PHASE_MAP,
    RHYTHM_MAP,
)
from .device import MedelaPumpDevice
from .entity import MedelaEntity
from .parser import MedelaPumpState


@dataclass(frozen=True, kw_only=True)
class MedelaSensorDescription(SensorEntityDescription):
    value_fn: Callable[[MedelaPumpState], int | str | None]
    # Pump families that actually report this field. MDC pumps (Swing Maxi/Flex)
    # do not send rhythm/goal/alert/total-time, so those are Sonata-only.
    families: frozenset[str] = frozenset({"mdc", "sonata"})
    # Keep showing the last known value (restored across restarts) instead of
    # going unavailable when the pump disappears. For slow-moving values like
    # battery; session-scoped values should honestly go unavailable.
    retain: bool = False


SENSORS: tuple[MedelaSensorDescription, ...] = (
    MedelaSensorDescription(
        key="session_state",
        translation_key="session_state",
        device_class=SensorDeviceClass.ENUM,
        options=ALL_SESSION_STATES,
        value_fn=lambda s: s.effective_session_state,
    ),
    MedelaSensorDescription(
        key="phase",
        translation_key="phase",
        device_class=SensorDeviceClass.ENUM,
        options=list(PHASE_MAP.values()),
        value_fn=lambda s: s.phase,
    ),
    MedelaSensorDescription(
        key="rhythm",
        translation_key="rhythm",
        device_class=SensorDeviceClass.ENUM,
        options=list(RHYTHM_MAP.values()),
        families=frozenset({"sonata"}),
        value_fn=lambda s: s.rhythm,
    ),
    MedelaSensorDescription(
        key="alert",
        translation_key="alert",
        device_class=SensorDeviceClass.ENUM,
        options=list(dict.fromkeys(list(ALERT_MAP.values()) + ["unknown"])),
        entity_category=EntityCategory.DIAGNOSTIC,
        families=frozenset({"sonata"}),
        value_fn=lambda s: s.alert,
    ),
    MedelaSensorDescription(
        key="timer",
        translation_key="timer",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.timer,
    ),
    MedelaSensorDescription(
        key="goal_time",
        translation_key="goal_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        families=frozenset({"sonata"}),
        value_fn=lambda s: s.goal_time,
    ),
    MedelaSensorDescription(
        key="pump_level",
        translation_key="pump_level",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:gauge",
        value_fn=lambda s: s.pump_level,
    ),
    MedelaSensorDescription(
        key="battery_level",
        translation_key="battery_level",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        retain=True,
        value_fn=lambda s: s.battery_level,
    ),
    MedelaSensorDescription(
        key="total_time",
        translation_key="total_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        families=frozenset({"sonata"}),
        value_fn=lambda s: s.total_time,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MedelaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device = entry.runtime_data
    family = device.family
    entities: list[MedelaEntity] = [
        MedelaSensor(device, desc)
        for desc in SENSORS
        if family == "unknown" or family in desc.families
    ]
    entities.append(MedelaConnectionSensor(device))
    async_add_entities(entities)


class MedelaConnectionSensor(MedelaEntity, SensorEntity):
    """Whether Home Assistant is connected, or leaves the idle pump alone."""

    _attr_translation_key = "connection"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = CONNECTION_STATES
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, device: MedelaPumpDevice) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.address}_connection"

    @property
    def native_value(self) -> str:
        return self._device.connection_state

    @property
    def available(self) -> bool:
        return True


class MedelaSensor(MedelaEntity, RestoreSensor):
    entity_description: MedelaSensorDescription
    _restored: int | str | None = None

    def __init__(
        self, device: MedelaPumpDevice, description: MedelaSensorDescription
    ) -> None:
        super().__init__(device)
        self.entity_description = description
        self._attr_unique_id = f"{device.address}_{description.key}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.entity_description.retain and (
            data := await self.async_get_last_sensor_data()
        ):
            self._restored = data.native_value

    @property
    def native_value(self) -> int | str | None:
        live = self.entity_description.value_fn(self._device.state)
        if live is None and self.entity_description.retain:
            return self._restored
        return live

    @property
    def available(self) -> bool:
        if self.entity_description.retain and self.native_value is not None:
            return True
        return super().available
