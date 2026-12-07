"""Idle disconnect ("parking") and connect backoff."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from bleak.exc import BleakError

from custom_components.medela_pump import device as device_mod
from custom_components.medela_pump.device import MedelaPumpDevice


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    c = Clock()
    with patch.object(device_mod.time, "monotonic", c):
        yield c


def _connected_device(clock: Clock, **kwargs) -> MedelaPumpDevice:
    dev = MedelaPumpDevice("AA:BB:CC:DD:EE:FF", name="Freestyle", **kwargs)
    dev._connected = True
    dev._client = AsyncMock(is_connected=True)
    dev._last_update = clock.now
    dev._last_activity = clock.now
    return dev


async def test_idle_pump_gets_parked(clock) -> None:
    dev = _connected_device(clock, idle_timeout=180, park_timeout=900)
    dev.state.session_state = "stopped"

    clock.now += 179
    dev._last_update = clock.now
    await dev.async_watchdog(may_connect=True)
    assert dev.connection_state == "connected"

    clock.now += 2
    dev._last_update = clock.now
    await dev.async_watchdog(may_connect=True)
    assert dev.parked
    assert dev.connection_state == "idle"
    assert dev.state.session_state == "idle"
    assert dev.available  # idle values stay visible
    assert not dev.may_connect()


async def test_running_session_keeps_connection(clock) -> None:
    dev = _connected_device(clock, idle_timeout=180, park_timeout=900)
    dev.state.session_state = "running"
    for _ in range(40):
        clock.now += 15
        dev._last_update = clock.now
        await dev.async_watchdog(may_connect=True)
    assert dev.connection_state == "connected"


async def test_stale_pause_does_not_hold_connection(clock) -> None:
    # A "paused" replayed on connect, with no state change seen since.
    dev = _connected_device(clock, idle_timeout=180, park_timeout=900)
    dev.state.session_state = "paused"
    clock.now += 200
    dev._last_update = clock.now
    await dev.async_watchdog(may_connect=True)
    assert dev.parked


async def test_idle_timeout_zero_never_parks(clock) -> None:
    dev = _connected_device(clock, idle_timeout=0, park_timeout=900)
    dev.state.session_state = "stopped"
    clock.now += 10_000
    dev._last_update = clock.now
    await dev.async_watchdog(may_connect=True)
    assert dev.connection_state == "connected"


async def test_park_timeout_and_unpark(clock) -> None:
    dev = _connected_device(clock, idle_timeout=60, park_timeout=900)
    clock.now += 61
    dev._last_update = clock.now
    await dev.async_watchdog(may_connect=True)
    assert dev.parked and not dev.may_connect()

    clock.now += 899
    assert not dev.may_connect()
    clock.now += 2
    assert dev.may_connect()
    assert not dev.parked

    # Pump going quiet (sleep / off) also unparks.
    dev._parked_at = clock.now
    dev.unpark()
    assert dev.may_connect()


async def test_park_timeout_zero_waits_for_sleep(clock) -> None:
    dev = _connected_device(clock, idle_timeout=60, park_timeout=0)
    clock.now += 61
    dev._last_update = clock.now
    await dev.async_watchdog(may_connect=True)
    clock.now += 100_000
    assert not dev.may_connect()


async def test_failed_connect_backs_off(clock) -> None:
    dev = MedelaPumpDevice("AA:BB:CC:DD:EE:FF", name="Freestyle", ble_device=object())
    with patch.object(
        device_mod, "establish_connection", AsyncMock(side_effect=BleakError("nope"))
    ):
        assert dev.may_connect()
        assert not await dev.async_connect()
        assert not dev.may_connect()
        clock.now += 15
        assert dev.may_connect()
        assert not await dev.async_connect()
        clock.now += 15
        assert not dev.may_connect()  # 30 s now
        clock.now += 15
        assert dev.may_connect()
        for _ in range(10):
            await dev.async_connect()
        assert dev._backoff == 300
