"""Persistent BLE connection manager for a Medela pump.

Establishes a connection via bleak-retry-connector, performs the (best-effort)
pairing handshake, subscribes to the live characteristics via GATT notifications
and pushes decoded state to registered callbacks. Auto-reconnects when the pump
re-advertises (driven by Home Assistant's Bluetooth callbacks in __init__.py).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Callable

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.exc import BleakError
from bleak_retry_connector import establish_connection

from .const import (
    ACTIVE_SESSION_SERVICE,
    CONNECT_BACKOFF_MAX,
    CONNECT_BACKOFF_MIN,
    DEFAULT_IDLE_TIMEOUT,
    DEFAULT_PARK_TIMEOUT,
    PAUSE_ACTIVE_SECONDS,
    DEVICE_INFO_CHARACTERISTICS,
    LIVE_CHARACTERISTICS,
    MDC_AUTH_HEADER,
    MDC_DOWNSTREAM,
    MDC_SERVICE,
    MDC_UPSTREAM,
    MIDIAS_CHARACTERISTIC,
    MIDIAS_SERVICE_FLEX,
    MIDIAS_SERVICE_SONATA,
    PAIRING_MAGIC,
    STALE_SECONDS,
    TIMER_ACTIVE_SECONDS,
)
from .parser import MedelaPumpState, decode_characteristic, decode_mdc_frame

_LOGGER = logging.getLogger(__name__)

# Notify-capable live characteristics (the pump pushes these during a session).
# Everything in LIVE_CHARACTERISTICS is attempted for notify; those that only
# support read are picked up by the initial read pass.


class MedelaPumpDevice:
    """Owns the connection + decoded state for one pump."""

    def __init__(
        self,
        address: str,
        name: str | None = None,
        ble_device: BLEDevice | None = None,
        family_hint: str | None = None,
        idle_timeout: float = DEFAULT_IDLE_TIMEOUT * 60,
        park_timeout: float = DEFAULT_PARK_TIMEOUT * 60,
    ) -> None:
        self._ble_device = ble_device
        self.address = address
        self.name = name or (ble_device.name if ble_device else None) or "Medela Pump"
        self._family_hint = family_hint
        self.state = MedelaPumpState()
        self.device_info: dict[str, str] = {}
        self._client: BleakClient | None = None
        self._callbacks: list[Callable[[MedelaPumpState], None]] = []
        self._connect_lock = asyncio.Lock()
        self._connected = False
        self._expected_disconnect = False
        self._last_update: float = 0.0
        self._timer_advanced_at: float | None = None
        self._service_uuids: set[str] = set()
        # Battery saving (see CONF_IDLE_TIMEOUT in const.py). Timeouts are in
        # seconds; 0 disables idle disconnect / the park timeout respectively.
        self.idle_timeout = idle_timeout
        self.park_timeout = park_timeout
        self._last_activity: float = 0.0
        self._state_changed_at: float = 0.0
        self._parked_at: float | None = None
        self._next_attempt: float = 0.0
        self._backoff: float = 0.0

    @property
    def family(self) -> str:
        """Which telemetry family this pump exposes: 'mdc' (Swing Maxi / Flex),
        'sonata' (per-characteristic services), or 'unknown' (not yet discovered).
        Used to only create entities the pump actually reports. Falls back to
        the family persisted in the config entry so a setup while the pump is
        off still creates the right entity set."""
        if MDC_SERVICE.lower() in self._service_uuids:
            return "mdc"
        if ACTIVE_SESSION_SERVICE.lower() in self._service_uuids:
            return "sonata"
        return self._family_hint or "unknown"

    # -- public API ---------------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._connected and self._client is not None and self._client.is_connected

    @property
    def available(self) -> bool:
        """Fresh data seen within STALE_SECONDS. Deliberately ignores the
        connection flag so a quick drop + watchdog reconnect doesn't blank
        every entity for the gap."""
        if self.parked:
            # Last known values (session reset to idle) stay meaningful.
            return self._last_update > 0
        return (
            self._last_update > 0
            and (time.monotonic() - self._last_update) < STALE_SECONDS
        )

    @property
    def parked(self) -> bool:
        """Idle-disconnected on purpose; we leave the pump alone so it can
        go to sleep."""
        return self._parked_at is not None

    @property
    def connection_state(self) -> str:
        if self.connected:
            return "connected"
        if self.parked:
            return "idle"
        return "disconnected"

    @property
    def session_active(self) -> bool:
        """A session is running (or briefly paused) right now."""
        state = self.state
        if state.timer_active or state.effective_session_state in (
            "running",
            "starting",
        ):
            return True
        return (
            state.session_state == "paused"
            and (time.monotonic() - self._state_changed_at) < PAUSE_ACTIVE_SECONDS
        )

    def unpark(self) -> None:
        """Allow connecting again (pump went quiet, or the user asked)."""
        if self._parked_at is not None:
            _LOGGER.debug("Medela pump %s unparked", self.address)
        self._parked_at = None
        self._next_attempt = 0.0
        self._backoff = 0.0

    def may_connect(self) -> bool:
        """Whether an automatic connection attempt is allowed right now."""
        now = time.monotonic()
        if self._parked_at is not None:
            if self.park_timeout <= 0 or now - self._parked_at < self.park_timeout:
                return False
            _LOGGER.debug("Medela pump %s park timeout over", self.address)
            self.unpark()
        return now >= self._next_attempt

    @property
    def stale(self) -> bool:
        """Connected but no data within STALE_SECONDS — a zombie connection."""
        return self.connected and not self.available

    @property
    def seconds_since_update(self) -> float | None:
        if self._last_update <= 0:
            return None
        return time.monotonic() - self._last_update

    def notify_listeners(self) -> None:
        """Re-fire callbacks so entities re-evaluate availability (used by a
        periodic timer to flip to unavailable when data goes stale)."""
        self._fire()

    @property
    def is_flex(self) -> bool:
        n = (self.name or "").lower()
        return any(k in n for k in ("freestyle", "solo", "duo", "maxi", "hands"))

    def set_ble_device(self, ble_device: BLEDevice) -> None:
        self._ble_device = ble_device
        self.address = ble_device.address

    def register_callback(
        self, callback: Callable[[MedelaPumpState], None]
    ) -> Callable[[], None]:
        self._callbacks.append(callback)

        def _unsub() -> None:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

        return _unsub

    def _fire(self) -> None:
        for cb in list(self._callbacks):
            try:
                cb(self.state)
            except Exception:  # noqa: BLE001 - never let a listener break the loop
                _LOGGER.exception("Error in Medela state callback")

    async def async_connect(self) -> bool:
        """Connect, pair, read device info, and subscribe. Idempotent."""
        if self.connected:
            return True
        if self._ble_device is None:
            return False  # pump never seen yet; wait for an advertisement
        async with self._connect_lock:
            if self.connected:
                return True
            try:
                self._expected_disconnect = False
                # Anything still in state is from before the gap; the timer in
                # particular must not be republished as if it were live (see
                # MedelaPumpState.feed_timer).
                self._reset_timer_tracking()
                client = await establish_connection(
                    BleakClient,
                    self._ble_device,
                    self.name,
                    self._on_disconnected,
                )
                self._client = client
                self._connected = True
                self._service_uuids = {s.uuid.lower() for s in client.services}
                _LOGGER.debug(
                    "Connected to Medela pump %s (family=%s)", self.address, self.family
                )
                # NOTE: the Swing Maxi streams all telemetry with no auth or
                # pairing write, so we do NOT send 0xA5 by default (avoids an
                # unnecessary write). Sonata pumps that need it can re-enable
                # via _async_pair.
                await self._async_read_device_info(client)
                await self._async_initial_read(client)
                await self._async_subscribe(client)
                await self._async_auth_mdc(client)
                now = time.monotonic()
                self._last_update = now
                # Give a fresh connection a full idle window before deciding
                # nothing is happening.
                self._last_activity = now
                self._backoff = 0.0
                self._next_attempt = 0.0
                self._fire()
                return True
            except (BleakError, asyncio.TimeoutError, OSError) as err:
                self._backoff = min(
                    max(self._backoff * 2, CONNECT_BACKOFF_MIN), CONNECT_BACKOFF_MAX
                )
                self._next_attempt = time.monotonic() + self._backoff
                _LOGGER.debug(
                    "Connect to %s failed (%s), next attempt in %.0fs",
                    self.address,
                    err,
                    self._backoff,
                )
                await self._safe_disconnect()
                return False

    async def async_stop(self) -> None:
        self._expected_disconnect = True
        await self._safe_disconnect()

    async def async_park(self) -> None:
        """Drop the connection because the pump is idle, so it can sleep."""
        _LOGGER.debug(
            "Medela pump %s idle for %.0fs, disconnecting to save battery",
            self.address,
            time.monotonic() - self._last_activity,
        )
        self._parked_at = time.monotonic()
        self._expected_disconnect = True
        await self._safe_disconnect()
        # Nothing is running (that is why we park), so say so instead of
        # leaving the last session's values frozen.
        self.state.session_state = "idle"
        self.state.phase = None
        self.state.pump_level = None
        self._fire()

    async def async_watchdog(self, may_connect: bool) -> None:
        """Periodic health check: tear down a stalled connection and reconnect
        directly (by address) — recovery must not depend on the pump
        re-advertising, and a zombie connection (connected but silent) blocks
        the advertisement-driven reconnect path entirely. Also drops the
        connection once the pump has been idle for the idle timeout."""
        if self.connected:
            now = time.monotonic()
            if self.session_active:
                self._last_activity = now
            elif self.idle_timeout > 0 and now - self._last_activity >= self.idle_timeout:
                await self.async_park()
                return
        if self.stale:
            _LOGGER.debug(
                "Medela pump %s stalled (no data for %.0fs), reconnecting",
                self.address,
                self.seconds_since_update or -1,
            )
            await self._safe_disconnect()
        if may_connect and not self.connected and self.may_connect():
            await self.async_connect()

    # -- connection internals ----------------------------------------------

    def _on_disconnected(self, _client: BleakClient) -> None:
        self._connected = False
        self._fire()
        if not self._expected_disconnect:
            _LOGGER.debug("Medela pump %s disconnected unexpectedly", self.address)

    def _reset_timer_tracking(self) -> None:
        self._timer_advanced_at = None
        self.state.reset_session_timer()

    def _refresh_timer_activity(self, previous: int | None) -> None:
        """Track whether the session timer is still ticking, so a mid-session
        connect can infer 'running' even though the pump keeps reporting the
        stale state it last transitioned to."""
        now = time.monotonic()
        if self.state.timer is not None and self.state.timer != previous:
            self._timer_advanced_at = now
        self.state.timer_active = (
            self._timer_advanced_at is not None
            and (now - self._timer_advanced_at) < TIMER_ACTIVE_SECONDS
        )

    async def _safe_disconnect(self) -> None:
        self._connected = False
        self._reset_timer_tracking()
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.disconnect()
            except (BleakError, OSError):
                pass

    async def _async_pair(self, client: BleakClient) -> None:
        """Best-effort pairing confirmation (write 0xA5 to the midias char).

        Some pumps only start streaming notifications after this. Failure is
        non-fatal: several models don't expose the midias service at all.
        """
        services = {s.uuid.lower() for s in client.services}
        candidates = []
        if self.is_flex and MIDIAS_SERVICE_FLEX.lower() in services:
            candidates.append(MIDIAS_SERVICE_FLEX)
        if MIDIAS_SERVICE_SONATA.lower() in services:
            candidates.append(MIDIAS_SERVICE_SONATA)
        for service in candidates:
            try:
                await client.write_gatt_char(MIDIAS_CHARACTERISTIC, PAIRING_MAGIC, response=True)
                _LOGGER.debug("Sent pairing 0xA5 on service %s", service)
                return
            except (BleakError, OSError) as err:
                _LOGGER.debug("Pairing write on %s failed: %s", service, err)

    async def _async_auth_mdc(self, client: BleakClient) -> None:
        """Authenticate on the MDC downstream channel (Flex / Swing Maxi).

        The app writes `81 0B 01 00 <token>` right after connecting, where
        token = the first 16 hex chars of MD5("<MAC>:0") as ASCII bytes.
        Live data streams without it, but the pump appears to drop or silence
        unauthenticated clients after ~30 s, so we mimic the app. Best-effort:
        Sonata pumps have no MDC channel and skip this.
        """
        if self.family != "mdc":
            return
        digest = hashlib.md5(f"{self.address.upper()}:0".encode()).hexdigest()
        frame = MDC_AUTH_HEADER + digest[:16].encode()
        try:
            await client.write_gatt_char(MDC_DOWNSTREAM, frame, response=True)
            _LOGGER.debug("MDC auth written for %s", self.address)
        except (BleakError, OSError) as err:
            _LOGGER.debug("MDC auth write failed for %s: %s", self.address, err)

    async def _async_read_device_info(self, client: BleakClient) -> None:
        for key, uuid in DEVICE_INFO_CHARACTERISTICS.items():
            try:
                raw = await client.read_gatt_char(uuid)
                self.device_info[key] = raw.decode("utf-8", "replace").strip("\x00").strip()
            except (BleakError, OSError):
                continue

    async def _async_initial_read(self, client: BleakClient) -> None:
        for uuid in LIVE_CHARACTERISTICS.values():
            try:
                raw = await client.read_gatt_char(uuid)
                decode_characteristic(self.state, uuid, bytes(raw))
            except (BleakError, OSError):
                continue  # notify-only chars simply aren't readable

    async def _async_subscribe(self, client: BleakClient) -> None:
        subscribed = 0
        # MDC multiplexed channel (Swing Maxi / Flex) — the primary telemetry
        # source for those pumps.
        try:
            await client.start_notify(MDC_UPSTREAM, self._notification_handler)
            subscribed += 1
        except (BleakError, OSError):
            pass  # pump doesn't expose the MDC channel (e.g. Sonata)
        # Per-characteristic services (Sonata-style) + standard battery.
        for uuid in LIVE_CHARACTERISTICS.values():
            try:
                await client.start_notify(uuid, self._notification_handler)
                subscribed += 1
            except (BleakError, OSError):
                continue  # read-only or absent chars
        _LOGGER.debug("Subscribed to %d characteristics", subscribed)

    def _notification_handler(
        self, characteristic: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        raw = bytes(data)
        previous_timer = self.state.timer
        previous_state = self.state.session_state
        if characteristic.uuid.lower() == MDC_UPSTREAM:
            changed = decode_mdc_frame(self.state, raw)
        else:
            changed = decode_characteristic(self.state, characteristic.uuid, raw)
        # Any recognised frame (even an unchanged repeat) counts as liveness.
        if changed:
            self._last_update = time.monotonic()
            # Re-evaluated on every frame (the battery heartbeat alone keeps
            # this ticking ~every 5 s) so the session goes idle promptly.
            self._refresh_timer_activity(previous_timer)
            if self.state.session_state != previous_state:
                self._state_changed_at = self._last_update
            if self.session_active:
                self._last_activity = self._last_update
            self._fire()
