"""Constants and GATT map for the Medela breast pump integration.

All UUIDs reverse-engineered from the Medela Family app (com.medela.mymedela.live
v6.8.200). See MEDELA_BLE_PROTOCOL.md for provenance.
"""

from __future__ import annotations

DOMAIN = "medela_pump"

# Config-entry data key: telemetry family ('mdc'/'sonata') persisted after the
# first successful connect, so setups while the pump is off create the right
# entity set instead of all of them.
CONF_FAMILY = "family"

# Mark entities unavailable if no notification arrives for this long, even if
# BLE still believes it is connected (guards a stalled/zombie connection). The
# pump emits a battery heartbeat every ~5s while awake, so this is generous.
STALE_SECONDS = 30

# --- Idle disconnect (battery saving) --------------------------------------
# While a client is connected the pump keeps its radio (and itself) awake, so
# holding the connection open around the clock drains the battery and stops
# the pump from switching itself off. Once no session activity has been seen
# for the idle timeout we drop the connection and "park": no reconnects until
# the pump has gone quiet (slept / was switched off) and advertises again, or
# until the park timeout has passed.
CONF_IDLE_TIMEOUT = "idle_timeout"
CONF_PARK_TIMEOUT = "park_timeout"
DEFAULT_IDLE_TIMEOUT = 3  # minutes, 0 = never disconnect
DEFAULT_PARK_TIMEOUT = 15  # minutes, 0 = only reconnect after the pump slept

# A "paused" state only counts as activity this long after the state last
# changed. The pump replays its last transition on connect, so a stale
# "paused" must not keep the connection open forever.
PAUSE_ACTIVE_SECONDS = 15 * 60

# Backoff for failed connection attempts (seconds). Advertisements arrive
# roughly every second, so without this a pump that refuses connections is hit
# with a new attempt continuously.
CONNECT_BACKOFF_MIN = 15
CONNECT_BACKOFF_MAX = 300

# Connection sensor states.
CONNECTION_STATES = ["connected", "idle", "disconnected"]

# Watchdog cadence: reconnect attempts + stale detection. Must be shorter than
# STALE_SECONDS so a stalled connection is torn down within one stale window.
WATCHDOG_SECONDS = 15

# --- Session timer gating -------------------------------------------------
# The pump retains the *previous* session's final timer value and replays it on
# connect (and holds it while idle), so a raw publish replays a stale duration
# — often >15 min — into HA the moment the pump is switched on for a new
# session. We therefore only expose the timer once we have seen it advance,
# which only happens while a session is genuinely running.
#
# Largest per-frame increment still considered "the counter is ticking". Frames
# arrive ~1/s; the slack absorbs dropped notifications without accepting the
# jump from a retained value to a live one.
TIMER_ADVANCE_MAX = 10

# How long after the last advance the timer still counts as active. Used to
# infer a running session when the pump doesn't send a state frame (it only
# emits 0x81 0x03 on transitions, so connecting mid-session reports the stale
# "stopped" it was in when it last talked to a client).
TIMER_ACTIVE_SECONDS = 5

# Advertised service UUIDs used for discovery / scan matching.
ADV_SERVICE_FEE7 = "0000fee7-0000-1000-8000-00805f9b34fb"
ADV_SERVICE_MIDIAS_OLD = "2e0f0000-1893-474e-b1de-00001ade3e00"

# Vendor 128-bit base for the main pump services: XXXXXXXX + this suffix.
_VENDOR_BASE = "-9faf-4449-b99b-00001ade3e00"


def _v(prefix: str) -> str:
    """Build a full vendor UUID from its 8-hex-digit prefix."""
    return f"{prefix}{_VENDOR_BASE}"


def _sig(short: str) -> str:
    """Build a full 128-bit UUID from a 16-bit SIG short id."""
    return f"0000{short}-0000-1000-8000-00805f9b34fb"


# --- Battery service (SIG) ---
BATTERY_SERVICE = _sig("180f")
BATTERY_LEVEL = _sig("2a19")

# --- Device Information service (SIG) ---
DEVICE_INFO_SERVICE = _sig("180a")
MODEL_NUMBER = _sig("2a24")
SERIAL_NUMBER = _sig("2a25")
FIRMWARE_REVISION = _sig("2a26")
HARDWARE_REVISION = _sig("2a27")
SOFTWARE_REVISION = _sig("2a28")
MANUFACTURER_NAME = _sig("2a29")

# --- Active Session service (6b18) ---
ACTIVE_SESSION_SERVICE = _v("6b180000")
CURRENT_TIMER = _v("6b180100")
PUMP_LEVEL = _v("6b180200")
RHYTHM_LEVEL = _v("6b180300")
PHASE_LEVEL = _v("6b180400")
GOAL_TIME = _v("6b180600")
RECORD_INDEX = _v("6b180800")

# --- Device State service (9070) ---
DEVICE_STATE_SERVICE = _v("90700000")
SESSION_STATE = _v("90700200")
ALERT_STATE = _v("90700300")

# --- Power service (7ee2) ---
POWER_SERVICE = _v("7ee20000")
BATTERY_CHARGING = _v("7ee20100")
POWER_CONNECTED = _v("7ee20200")

# --- Time service (bcd3) ---
TIME_SERVICE = _v("bcd30000")
TIME_SET = _v("bcd30100")
TOTAL_TIME = _v("bcd30200")

# --- Session History service (4ed1) ---
SESSION_HISTORY_SERVICE = _v("4ed10000")
RACP = _v("4ed10100")
SESSION_HISTORY_RECORDS = _v("4ed10200")

# --- Midias / pairing ---
MIDIAS_SERVICE_SONATA = "2e0f0000-1893-474e-b1de-00001ade3e00"
MIDIAS_SERVICE_FLEX = "ca710000-12e9-48cb-80d7-00001ade3e00"
MIDIAS_CHARACTERISTIC = _v("f6710100")
PAIRING_MAGIC = bytes([0xA5])

# --- MDC generic command channel (Flex / Swing Maxi) ---
MDC_SERVICE = "00000000-ad0f-4013-9374-00001ade3e00"
MDC_DOWNSTREAM = "00000002-ad0f-4013-9374-00001ade3e00"
MDC_UPSTREAM = "00000003-ad0f-4013-9374-00001ade3e00"

# MDC auth frame header (81 0B 01 00 + 16-byte token). The app sends this right
# after connecting; token = first 16 hex chars of MD5("<MAC>:0") as ASCII
# (traced from getMD5DataSwingMaxi/unpack in the decompiled app). Without it
# the pump appears to drop/silence the client after ~30 s.
MDC_AUTH_HEADER = bytes([0x81, 0x0B, 0x01, 0x00])


# --- Enumerations (from decompiled app) ---
SESSION_STATE_MAP = {
    0: "idle",
    1: "stopped",
    3: "running",
    4: "paused",
    5: "finished",
}

PHASE_MAP = {
    0: "stimulation",
    1: "expression",
}

RHYTHM_MAP = {
    0: "signature",
    1: "lifestyle",
}

ALERT_MAP = {
    0: "none",
    2: "low_battery",
    32: "air_leak",
}

# --- MDC channel enums (Swing Maxi / Flex family) ---
# Empirically confirmed on Swing Maxi, firmware V1.1.0.301222. The MDC upstream
# characteristic (00000003) multiplexes several fields, keyed by (TYPE, SUBOP):
#   (0x81, 0x03) session state, (0x81, 0x07) mode, (0x81, 0x09) level,
#   (0x81, 0x0a) timer u32le, (0x00, 0x0a) battery, (0x87, 0x17) summary.
MDC_STATE_MAP = {
    0: "stopped",
    1: "running",
    2: "paused",
    3: "starting",
}
# Mode byte. The app computes phaseLevel = (byte == 0xFF ? 1 : 0), and
# PUMP_PHASE = ['stimulation', 'expression'], so 0xFF => expression, else
# stimulation. (Confirmed against the app's readSwingMaxiAllCharacterstics.)
MDC_MODE_MAP = {
    0xFE: "stimulation",
    0xFF: "expression",
}

# Union of all session-state strings either code path can produce.
ALL_SESSION_STATES = ["idle", "stopped", "running", "paused", "finished", "starting"]

# Live characteristics we subscribe to (notify) and/or read once on connect.
# name -> uuid
LIVE_CHARACTERISTICS: dict[str, str] = {
    "timer": CURRENT_TIMER,
    "pump_level": PUMP_LEVEL,
    "rhythm": RHYTHM_LEVEL,
    "phase": PHASE_LEVEL,
    "goal_time": GOAL_TIME,
    "record_index": RECORD_INDEX,
    "session_state": SESSION_STATE,
    "alert_state": ALERT_STATE,
    "battery_charging": BATTERY_CHARGING,
    "power_connected": POWER_CONNECTED,
    "total_time": TOTAL_TIME,
    "battery_level": BATTERY_LEVEL,
}

DEVICE_INFO_CHARACTERISTICS: dict[str, str] = {
    "model": MODEL_NUMBER,
    "serial": SERIAL_NUMBER,
    "firmware": FIRMWARE_REVISION,
    "hardware": HARDWARE_REVISION,
    "software": SOFTWARE_REVISION,
    "manufacturer": MANUFACTURER_NAME,
}
