"""Pure decoding logic for Medela pump BLE characteristic values.

Kept free of Home Assistant / bleak imports so it can be unit-tested in isolation.
Decoding rules come from the decompiled app (MEDELA_BLE_PROTOCOL.md):

* Most single-value characteristics are big-endian integers
  (app does ``parseInt(buffer.toHexString(), 16)``).
* ``total_time`` is a little-endian uint32.
* ``battery_level`` is a plain uint8 percentage.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from .const import (
    ALERT_MAP,
    ALERT_STATE,
    BATTERY_CHARGING,
    BATTERY_LEVEL,
    CURRENT_TIMER,
    GOAL_TIME,
    MDC_MODE_MAP,
    MDC_STATE_MAP,
    PHASE_LEVEL,
    PHASE_MAP,
    POWER_CONNECTED,
    PUMP_LEVEL,
    RECORD_INDEX,
    RHYTHM_LEVEL,
    RHYTHM_MAP,
    SESSION_STATE,
    SESSION_STATE_MAP,
    TIMER_ADVANCE_MAX,
    TOTAL_TIME,
)


def _be_int(data: bytes) -> int:
    """Big-endian unsigned int (matches app's hex->parseInt)."""
    return int.from_bytes(data, "big")


def _le_u32(data: bytes) -> int:
    return int.from_bytes(data[:4].ljust(4, b"\x00"), "little")


@dataclass
class MedelaPumpState:
    """Live telemetry decoded from the pump. ``None`` = not yet received."""

    timer: int | None = None            # session elapsed, seconds
    goal_time: int | None = None        # session goal, seconds
    pump_level: int | None = None       # vacuum level (integer)
    rhythm: str | None = None           # 'signature' | 'lifestyle'
    rhythm_raw: int | None = None
    phase: str | None = None            # 'stimulation' | 'expression'
    phase_raw: int | None = None
    session_state: str | None = None    # 'idle'|'stopped'|'running'|'paused'|'finished'
    session_state_raw: int | None = None
    alert: str | None = None            # 'none'|'low_battery'|'air_leak'
    alert_raw: int | None = None
    battery_level: int | None = None    # percent
    charging: bool | None = None        # BATTERY_CHARGING bit
    power_connected: bool | None = None # POWER_CONNECTED (mains/dock)
    total_time: int | None = None       # lifetime pumping seconds
    record_index: int | None = None     # active session id
    last_session_timestamp: int | None = None  # from MDC summary frame

    # Timer gating (see TIMER_ADVANCE_MAX). ``timer`` is the *published* value
    # and stays None until the counter is confirmed to be ticking; ``timer_raw``
    # is whatever the pump last reported, gated or not.
    timer_raw: int | None = None
    timer_live: bool = False
    # Set by the device layer: the timer advanced within TIMER_ACTIVE_SECONDS.
    timer_active: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def feed_timer(self, value: int) -> None:
        """Record a raw timer reading, publishing it only once the counter is
        confirmed to be advancing.

        The pump replays its last session's final timer on connect and holds it
        while idle, so the first value after a (re)connect is never trustworthy
        — publishing it fires any "session longer than N minutes" automation at
        the exact moment a *new* session begins. A value that only ever repeats
        (idle hold) never gets published; one that climbs by a plausible step
        does.
        """
        prev, self.timer_raw = self.timer_raw, value
        if prev is not None and 0 < value - prev <= TIMER_ADVANCE_MAX:
            self.timer_live = True          # ticking => a session is running
        elif prev is None or value < prev:
            # First value after a (re)connect, or the counter reset for a new
            # session. Either way, wait for the next tick to confirm.
            self.timer_live = False
        # A repeat (value == prev) changes nothing: after a confirmed session it
        # keeps the finished duration published, and while idle it stays gated.
        self.timer = value if self.timer_live else None

    def reset_session_timer(self) -> None:
        """Forget the timer across a (re)connect.

        Whatever the pump sends first afterwards is retained data, not live
        telemetry, so it must re-qualify before being published.
        """
        self.timer = None
        self.timer_raw = None
        self.timer_live = False
        self.timer_active = False

    @property
    def effective_session_state(self) -> str | None:
        """Session state, corrected by the timer.

        The pump only emits a state frame on a *transition*, so a client that
        connects mid-session is told the state the pump was last in — usually
        "stopped" — and never hears otherwise for the rest of the session. An
        advancing timer is unambiguous evidence to the contrary.
        """
        if self.timer_active and self.session_state in (
            None, "stopped", "idle", "finished",
        ):
            return "running"
        return self.session_state

    @property
    def running(self) -> bool | None:
        state = self.effective_session_state
        if state is None:
            return None
        return state == "running"


def decode_characteristic(state: MedelaPumpState, uuid: str, data: bytes) -> bool:
    """Update ``state`` in place from a characteristic value.

    Returns True if a known characteristic was decoded, False otherwise.
    Robust to empty payloads (ignored).
    """
    uuid = uuid.lower()
    if not data:
        return uuid in _KNOWN

    if uuid == CURRENT_TIMER:
        state.feed_timer(_be_int(data))
    elif uuid == GOAL_TIME:
        state.goal_time = _be_int(data)
    elif uuid == PUMP_LEVEL:
        state.pump_level = _be_int(data)
    elif uuid == RHYTHM_LEVEL:
        state.rhythm_raw = _be_int(data)
        state.rhythm = RHYTHM_MAP.get(state.rhythm_raw)
    elif uuid == PHASE_LEVEL:
        state.phase_raw = _be_int(data)
        state.phase = PHASE_MAP.get(state.phase_raw)
    elif uuid == SESSION_STATE:
        state.session_state_raw = _be_int(data)
        state.session_state = SESSION_STATE_MAP.get(state.session_state_raw)
    elif uuid == ALERT_STATE:
        state.alert_raw = _be_int(data)
        state.alert = ALERT_MAP.get(state.alert_raw, "unknown")
    elif uuid == BATTERY_LEVEL:
        state.battery_level = _be_int(data)
    elif uuid == BATTERY_CHARGING:
        state.charging = bool(_be_int(data))
    elif uuid == POWER_CONNECTED:
        state.power_connected = bool(_be_int(data))
    elif uuid == TOTAL_TIME:
        state.total_time = _le_u32(data)
    elif uuid == RECORD_INDEX:
        state.record_index = _be_int(data)
    else:
        return False
    return True


_KNOWN = {
    CURRENT_TIMER, GOAL_TIME, PUMP_LEVEL, RHYTHM_LEVEL, PHASE_LEVEL,
    SESSION_STATE, ALERT_STATE, BATTERY_LEVEL, BATTERY_CHARGING,
    POWER_CONNECTED, TOTAL_TIME, RECORD_INDEX,
}


# --------------------------------------------------------------------------
# MDC channel (Swing Maxi / Flex). One characteristic (00000003) multiplexes
# fields keyed by the first two bytes (TYPE, SUBOP). Verified on Swing Maxi.
# --------------------------------------------------------------------------

def decode_mdc_frame(state: MedelaPumpState, data: bytes) -> bool:
    """Update ``state`` from one MDC upstream indication frame.

    Frame = ``[TYPE][SUBOP][payload @ offset 2 ...]``. Byte offsets/endianness
    and value maps verified against the app's ``readSwingMaxiAllCharacterstics``
    notification handler (hermes_decompiled.js ~line 1663570).
    """
    if len(data) < 3:
        # every recognised frame carries at least one payload byte at offset 2
        return False

    type_, subop = data[0], data[1]

    if (type_, subop) == (0x00, 0x0A):        # battery: [00 0a charge percent]
        state.battery_level = data[3] if len(data) > 3 else data[2]
        state.charging = data[2] == 4          # app: batteryCharging = (byte2 == 4)
    elif type_ == 0x81 and subop == 0x0A:      # timer: UInt16LE at offset 3
        if len(data) >= 5:
            state.feed_timer(int.from_bytes(data[3:5], "little"))
    elif type_ == 0x81 and subop == 0x09:      # vacuum level: byte2 + 1  (=> 1..9)
        state.pump_level = data[2] + 1
    elif type_ == 0x81 and subop == 0x07:      # mode: 0xFF => expression else stimulation
        state.phase_raw = data[2]
        state.phase = MDC_MODE_MAP.get(data[2], "stimulation")
    elif type_ == 0x81 and subop == 0x03:      # session state: raw 0/1/2/3
        state.session_state_raw = data[2]
        state.session_state = MDC_STATE_MAP.get(data[2])
    elif type_ in (0x86, 0x87) and subop == 0x17:  # session summary: u16LE index @2
        state.record_index = int.from_bytes(data[2:4], "little")
        # Bytes 4..8 look like a unix timestamp on-wire but the app's handler
        # does not decode them here; expose best-effort as a diagnostic.
        if len(data) >= 8:
            ts = int.from_bytes(data[4:8], "little")
            if ts:
                state.last_session_timestamp = ts
    else:
        return False
    return True


# --------------------------------------------------------------------------
# Session history record parsing (optional; exposed as diagnostics/events).
# --------------------------------------------------------------------------

@dataclass
class SessionRecord:
    index: int
    timestamp: int          # unix seconds (0 / invalid if timestamp_invalid)
    duration: int           # seconds
    level: int | None = None
    phase: int | None = None
    pattern: int | None = None
    goal_time: int | None = None
    session_type: int | None = None
    aborted: bool = False
    goal_completed: bool = False
    goal_extended: bool = False
    auto_letdown: bool = False
    leaks_detected: bool = False
    timestamp_invalid: bool = False


def _bit(word: int, start: int, length: int = 1) -> int:
    return (word >> start) & ((1 << length) - 1)


def parse_session_record(data: bytes, is_flex: bool = False) -> SessionRecord:
    """Parse one history record.

    Sonata / non-Flex layout is big-endian (15 bytes); Flex is little-endian.
    See MEDELA_BLE_PROTOCOL.md section 5.
    """
    if is_flex:
        index = int.from_bytes(data[2:4], "little")
        timestamp = int.from_bytes(data[4:8], "little")
        duration = int.from_bytes(data[8:10], "little")
        level = data[10] + 1 if len(data) > 10 else None
        phase = (0 if data[11] == 0xFF else 1) if len(data) > 11 else None
        flags1 = int.from_bytes(data[14:16], "little") if len(data) >= 16 else 0
        flags2 = int.from_bytes(data[16:18], "little") if len(data) >= 18 else 0
        return SessionRecord(
            index=index,
            timestamp=timestamp,
            duration=duration,
            level=level,
            phase=phase,
            session_type=_bit(flags1, 0, 4),
            auto_letdown=(flags1 == 0xFFFF),
            timestamp_invalid=bool(flags2 & 0x0800),
        )

    # Sonata / non-Flex, big-endian
    index = int.from_bytes(data[0:2], "big")
    timestamp = int.from_bytes(data[2:6], "big")
    duration = int.from_bytes(data[6:8], "big")
    level = data[8] if len(data) > 8 else None
    pattern = data[9] if len(data) > 9 else None
    phase = data[10] if len(data) > 10 else None
    goal_time = int.from_bytes(data[11:13], "big") if len(data) >= 13 else None
    flags = int.from_bytes(data[13:15], "little") if len(data) >= 15 else 0
    return SessionRecord(
        index=index,
        timestamp=timestamp,
        duration=duration,
        level=level,
        pattern=pattern,
        phase=phase,
        goal_time=goal_time,
        session_type=_bit(flags, 0, 4),
        aborted=bool(_bit(flags, 4)),
        goal_completed=bool(_bit(flags, 5)),
        goal_extended=bool(_bit(flags, 6)),
        auto_letdown=bool(_bit(flags, 7)),
        leaks_detected=bool(_bit(flags, 8)),
        timestamp_invalid=bool(_bit(flags, 9)),
    )
