# Medela Breast Pump — Home Assistant integration

<img src="custom_components/medela_pump/brand/icon.png" alt="" width="96" align="right">

[![Validate](https://github.com/3DJupp/ha-medela-pump/actions/workflows/validate.yml/badge.svg)](https://github.com/3DJupp/ha-medela-pump/actions/workflows/validate.yml)
[![HACS](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)
[![Release](https://img.shields.io/github/v/release/3DJupp/ha-medela-pump)](https://github.com/3DJupp/ha-medela-pump/releases)

> **About this fork.** This integration was created by
> [@stirante](https://github.com/stirante) in
> [stirante/ha-medela-pump](https://github.com/stirante/ha-medela-pump). All
> the protocol reverse engineering and the original integration are their
> work. The upstream project may no longer be actively maintained, so this
> fork carries it on: battery saving, brand icons, a dashboard example and
> HACS store readiness. See [Credits](#credits).

Local-push Bluetooth integration for connected Medela breast pumps
(**Swing Maxi, Freestyle Flex, Duo, Solo, Sonata**). No cloud, no Medela app,
no account — Home Assistant talks to the pump directly over BLE.

**Read-only by design.** The pump's BLE protocol has no motor control (the
official app can't start/stop the pump either), so this integration exposes
sensors only. Protocol details: [docs/MEDELA_BLE_PROTOCOL.md](docs/MEDELA_BLE_PROTOCOL.md).

## Features

| Entity | Type | Notes |
|---|---|---|
| Session state | sensor (enum) | idle / stopped / running / paused / finished / starting |
| Pumping | binary_sensor | on while a session is running |
| Phase | sensor (enum) | stimulation / expression |
| Vacuum level | sensor | 1–9 |
| Session timer | sensor (duration) | elapsed time of the current session |
| Battery | sensor (%) | retained across restarts |
| Charging | binary_sensor | |
| Rhythm, Goal time, Alert, Air leak, Power connected, Lifetime pumping time | various | Sonata family only |
| Connection | sensor (enum, diagnostic) | connected / idle / disconnected |
| Connect now | button | connect immediately, even while the pump is left idle |

The integration detects the pump family on first connect and only creates the
entities your pump actually reports (7 for Swing Maxi / Flex, the full set for
Sonata).

Useful automations: "session finished" notifications, logging session durations,
low-battery alerts, a "currently pumping" indicator on a dashboard.

A ready-made Mushroom dashboard (compact card plus a detailed subview) is in
[docs/DASHBOARD.md](docs/DASHBOARD.md).

## Battery saving

The pump stays awake (Bluetooth LED lit) for as long as a client is connected.
Earlier versions held the connection open around the clock and reconnected
every few seconds, so the pump never switched itself off and its battery
drained ([#3](https://github.com/3DJupp/ha-medela-pump/issues/3)).

Now the integration lets the pump rest:

1. When no session has been running for the **idle timeout** (default 3 min),
   it disconnects. The *Connection* sensor shows `idle`, *Session state* shows
   `idle` and the battery keeps its last value.
2. It then leaves the pump alone. It connects again as soon as the pump has
   gone quiet (slept or was switched off) and advertises again, which is the
   moment you switch it on for the next session.
3. If the pump never goes quiet, it tries again after the **reconnect
   timeout** (default 15 min).
4. Failed connection attempts back off from 15 s up to 5 min instead of
   retrying on every advertisement.

Both timeouts are under **Settings → Devices & services → Medela Breast Pump →
Configure**. Set the idle timeout to 0 to keep the old always-connected
behaviour. Press **Connect now** to connect immediately.

## Requirements

- Home Assistant 2026.3 or newer. That is the first release that shows the
  brand icon and logo shipped with the integration; older versions would list
  it without an icon.
- A Bluetooth adapter usable by Home Assistant near the pump — the host's
  built-in radio or an [ESPHome Bluetooth Proxy](https://esphome.io/components/bluetooth_proxy.html).

## Installation

### HACS (recommended)

1. HACS → three-dot menu → **Custom repositories** → add
   `https://github.com/3DJupp/ha-medela-pump` as type **Integration**.
   (Once the repository is listed in the HACS default store, this step is
   not needed.)
2. Search for **Medela Breast Pump** in HACS and install it.
3. Restart Home Assistant.

### Manual

Copy `custom_components/medela_pump/` into your Home Assistant
`config/custom_components/` directory and restart.

## Setup

Power the pump on with Bluetooth active (hold the connection button until it
advertises). The pump is auto-discovered — accept the discovery notification,
or add it via **Settings → Devices & Services → Add Integration → Medela
Breast Pump**. No pairing code is needed.

If the pump is asleep during setup, the integration waits and connects
automatically the next time the pump advertises.

## Behavior notes

- Session sensors read `unknown` until the pump sends its first frame for them
  (typically when a session starts); battery/charging populate immediately.
- Entities go `unavailable` when no data has arrived for 30 s (pump off, out of
  range, or a stalled connection — a watchdog reconnects automatically).
  While the integration deliberately leaves an idle pump alone (see
  [Battery saving](#battery-saving)), entities keep their idle values instead.
- The pump replays the *previous* session's timer on connect; the integration
  gates the timer until it is confirmed to be ticking, so automations don't
  fire on stale values.
- The pump only reports state *transitions*, so when Home Assistant connects
  mid-session the "running" state is inferred from the advancing timer.

## Verified hardware

Confirmed end-to-end on a **Swing Maxi** (FW `V1.1.0.301222`) with Home
Assistant in Docker on a Raspberry Pi. Sonata-family support is implemented
from the same reverse-engineered protocol but has not been tested on hardware —
reports welcome via [issues](https://github.com/3DJupp/ha-medela-pump/issues).

## Credits

- [@stirante](https://github.com/stirante) wrote the original integration and
  reverse engineered the Medela BLE protocol
  ([stirante/ha-medela-pump](https://github.com/stirante/ha-medela-pump)).
  They noted that the original was built entirely with Claude Code, born out
  of the need to know when the pump had been running for a while.
- [@3DJupp](https://github.com/3DJupp) maintains this fork.

If the upstream project becomes active again, improvements from here are
happily offered back.

## Disclaimer

This project is not affiliated with or endorsed by Medela. "Medela" and the
Medela logo are trademarks of Medela AG; the logo is shipped only to identify
the supported devices in Home Assistant. It is a community
integration based on a reverse-engineered protocol; use at your own risk. It
never writes anything that changes pump behavior (the only writes are the
protocol's authentication frames).
