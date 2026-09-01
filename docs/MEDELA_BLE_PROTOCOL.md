# Medela Family — Bluetooth LE Protocol

## 1. Vendor base UUIDs

Two Medela 128‑bit base patterns appear:

- `XXXXXXXX-9faf-4449-b99b-00001ade3e00` — main pump services
- `XXXXXXXX-ad0f-4013-9374-00001ade3e00` — MDC generic command channel (Flex/Swing Maxi)

Plus standard SIG services (Battery `180f`, Device Information `180a`) and the advertised
service `0000fee7`.

---

## 2. Discovery / connection flow

### Scan filter
```
manager.startDeviceScan(
  [ "2e0f0000-1893-474e-b1de-00001ade3e00",   // MEDELA_PUMP_SERVICE_UUID_OLD (midias / Sonata)
    "0000fee7-0000-1000-8000-00805f9b34fb" ], // MEDELA_PUMP_SERVICE_UUID (advertised)
  { allowDuplicates: false }, cb)
```
A scanned device is recognised as *your* pump by a **MAC id embedded in the BLE
manufacturer data** (not the name):
- decode manufacturerData bytes; if `len <= 12` → `data.slice(2,8)` (6 bytes), else `data.slice(5,end)`.
- that id is matched against the stored `pumpId`.

### Pump family is chosen from `device.name` (lowercased, spaces/dashes stripped)
| name contains | family | code path |
|---|---|---|
| `sonata` | Sonata | midias/RACP path |
| `freestyle` | Freestyle Flex | MDC path |
| `maxi` / `duo` / `solo` / `hands` | Swing Maxi / hands‑free | MDC path |

On the pump display the user sees a **2‑char** (Flex) or **4‑char** (Sonata etc.) pump name
to confirm — that is UI guidance only.

### Connect sequence
1. `device.connect()` — **no options**, default connection params. *No explicit `requestMTU`
   call is made by the app* (left to ble‑plx / Android negotiation).
2. `device.discoverAllServicesAndCharacteristics()`.
3. Read Device Information (see §3), write the **pairing confirmation** (§6.1),
   set the device **clock** (§6.3), subscribe to the live characteristics (§4),
   then request **history** (§5).
4. Disconnect is **inferred** (no `onDisconnected` listener): a `pumpOffCount` counter plus
   polling scan/connection intervals re‑discover the pump. Teardown uses
   `manager.cancelDeviceConnection(deviceId)`.

---

## 3. GATT map

### Standard services
| Service | UUID | Characteristic | UUID | Meaning |
|---|---|---|---|---|
| Battery | `0000180f` | Battery Level | `00002a19` | 0–100 % (uint8) |
| Device Info | `0000180a` | Model `2a24`, Serial `2a25`, FW `2a26`, HW `2a27`, SW `2a28`, Mfr `2a29`, SysID `2a23`, PnP `2a50` | | UTF‑8 strings. (Serial stored only for Freestyle/Flex.) |
| — | | Client Char Config (CCCD) | `00002902` | notifications enable |

### Medela pump services (`…-9faf-4449-b99b-00001ade3e00`)
| Service | UUID | Characteristic | UUID | R/N/W |
|---|---|---|---|---|
| **Active Session** | `6b180000` | Current timer | `6b180100` | read+notify |
| | | **Pump/vacuum level** | `6b180200` | read+notify |
| | | **Rhythm level** | `6b180300` | read+notify |
| | | **Phase level** | `6b180400` | read+notify |
| | | Goal time | `6b180600` | read+notify |
| | | Record index (active session id) | `6b180800` | read+notify |
| **Device State** | `90700000` | **Session state** | `90700200` | read+notify |
| | | Alert state | `90700300` | notify |
| **Power** | `7ee20000` | Battery charging | `7ee20100` | notify |
| | | Power connected | `7ee20200` | notify |
| **Time** | `bcd30000` | Time (set clock) | `bcd30100` | **write** |
| | | Total time (lifetime) | `bcd30200` | notify (uint32 **LE** seconds) |
| **Session History** | `4ed10000` | RACP | `4ed10100` | **write**+indicate |
| | | History records | `4ed10200` | notify |
| **Midias (pairing)** | Sonata `2e0f0000-1893-474e-b1de-00001ade3e00` / Flex `ca710000-12e9-48cb-80d7-00001ade3e00` | Midias char | `f6710100` | **write** |

### MDC generic command channel (`…-ad0f-4013-9374-00001ade3e00`) — Flex / Swing Maxi
| Service | UUID | Characteristic | UUID | Dir |
|---|---|---|---|---|
| Device Communication | `00000000` | Downstream (app→device) | `00000002` | **write** |
| | | Upstream (device→app) | `00000003` | notify |

---

## 4. Live characteristics — decoding & meaning

Every value arrives base64‑encoded in `characteristic.value`. Two idioms:
- **single values** → `parseInt(Buffer.from(value,'base64').toHexString(),16)` (big‑endian int)
- **multi‑field records / total‑time** → `Buffer.readUInt16LE/BE`, `readUInt32LE/BE`, `readUInt8`

| Characteristic | UUID | Decode | Meaning / enum |
|---|---|---|---|
| Current timer | `6b180100` | BE int | elapsed session **seconds** |
| Pump level | `6b180200` | BE int | **vacuum level** (integer; Sonata default 2, Flex 3) |
| Rhythm level | `6b180300` | BE int | `0 = Signature`, `1 = Lifestyle` |
| Phase level | `6b180400` | BE int | **`0 = Stimulation`, `1 = Expression`** |
| Goal time | `6b180600` | BE int | session goal **seconds** |
| Session state | `90700200` | BE int | see enum below |
| Alert state | `90700300` | BE int | `0 = none`, `2 = low‑battery/pump alert`, `32 = air leak` |
| Power connected | `7ee20200` | BE int | mains/dock connected (bool‑ish) — *stored by app as `batteryCharging`* |
| Battery level | `2a19` | BE int | percent 0–100 (warns if `<5`) |
| Total time | `bcd30200` | uint32 **LE** | lifetime pumping seconds |

### Session state enum (`90700200`)
| Value | Meaning | App side‑effects |
|---|---|---|
| `1` | **Stopped / ended** | timers off, `isPumpRunning=false`, session inactive |
| `3` | **Running** (active pumping) | `isPumpRunning=true`, session active/started |
| `4` | **Paused** | session active, `connectionPause=true` |
| `5` | **Finished → save** | triggers history read (`getIndexAndFlagData`), runs once per session |
| `0` | idle / pump‑list refresh | — |

---

## 5. Session history

Two mechanisms depending on family. Both write a request, then read record notifications.
`idx` = last record index / active session id; `hi=(idx&0xFF00)>>8`, `lo=idx&0xFF`.

### Sonata — RACP (`4ed10100` write → `4ed10200` notify)
```
write [0x01,0x03,0x01,0x00,0x00, hi, lo]   // report stored records
```
(The `OP_CODE_REPORT_STORED_RECORDS = 0x31` constant exists but is used on the Swing‑Maxi
20‑byte path, not the Sonata/Flex writes above.)

### Flex / Swing Maxi — MDC channel (`00000002` write → `00000003` notify)
```
Flex  request all:  83 10 01 03 00 00 00 hi lo
Maxi  request all:  87 10 01 03 00 00 00 hi lo   (byte0 = 86 when a flag is set)
```

### History record layout
Records stream in, are collected, and parsed after a debounce. **Milk volume is always 0 —
the pump does not report volume.**

**Sonata / non‑Flex (big‑endian), 15 bytes:**
| Off | Type | Field |
|---|---|---|
| 0 | u16 BE | record index (`pumpRecordId`) |
| 2 | u32 BE | timestamp (unix s) |
| 6 | u16 BE | duration (s) |
| 8 | u8 | ending vacuum level |
| 9 | u8 | rhythm pattern |
| 10 | u8 | phase |
| 11 | u16 BE | goal time |
| 13 | u16 LE | flags: bits0‑3 sessionType, b4 aborted, b5 goalCompleted, b6 goalExtended, b7 autoLetdown, b8 leaksDetected, b9 timestampInvalid |

**Flex (little‑endian):**
| Off | Type | Field |
|---|---|---|
| 2 | u16 LE | record index |
| 4 | u32 LE | timestamp |
| 8 | u16 LE | duration |
| 10 | u8 (+1) | level |
| 11 | u8 | phase (`0xFF → 0` else `1`) |
| 14 | u16 LE | flags: bits0‑3 sessionType, `0xFFFF → autoLetdown` |
| 16 | u16 LE | flags: `& 0x0800 → timestampInvalid` |

---

## 6. Writes performed by the app (complete list)

All are `writeCharacteristicWithResponseForService` (with‑response).

### 6.1 Pairing confirmation — single byte `0xA5`
```
service = Flex "ca710000-…" / Sonata "2e0f0000-…"
char    = "f6710100-9faf-4449-b99b-00001ade3e00"
value   = 0xA5   (base64 "pQ==")
```
Behind the "hold phone close to pump to confirm pairing" prompt. Success = the GATT
write‑response resolving (the `0xA5` echo is logged, not asserted).

### 6.2 MD5 auth (Flex / Swing Maxi, MDC downstream `00000002`)
```
81 0B 01 00 <16‑byte token>
```
**Token traced** (`getMD5Data`/`getMD5DataSwingMaxi` + `unpack` in the Hermes bundle):
`token = ASCII bytes of the first 16 hex chars of MD5("<seed>:0")` where seed = the pump's
MAC address on Android (`pumpMacAddress`, e.g. `D1:83:AB:13:04:5F`) or the CoreBluetooth
peripheral `id` (UUID) on iOS. Since iOS hashes a phone‑local UUID the pump cannot know,
the pump likely doesn't validate the digest content — the write itself is what matters.
The app sends this immediately after connecting; suspected to prevent the pump dropping
silent clients after ~30 s (see HA integration `_async_auth_mdc`).

### 6.3 Set device clock
- **Sonata** → Time char `bcd30100`: 4 bytes `writeUInt32BE(epoch_seconds)` (**big‑endian**).
- **Flex/Maxi** → MDC downstream: `83 09 <epoch LE32>` (Flex) / `87 09 <epoch LE32>` (Maxi).

### 6.4 History requests — see §5.

### MDC downstream framing (`00000002`)
`[TYPE][SUBOP][payload…]` — TYPE `0x81`=auth, `0x83`=Flex, `0x86/0x87`=Swing Maxi;
SUBOP `0x09`=set‑time, `0x0B`=MD5 auth, `0x10`=history request.

---

## 6b. Swing Maxi live telemetry

Captured from a real **Swing Maxi** (FW `V1.1.0.301222`, serial `P20242910406`) and
cross‑checked against the app's `readSwingMaxiAllCharacterstics` handler. The Swing Maxi
exposes **none** of the Sonata `6b18/9070/7ee2/bcd3/4ed1` services — *all* live telemetry
arrives as multiplexed frames on **MDC upstream `00000003` (indicate)**. Frame =
`[TYPE][SUBOP][payload @ offset 2 …]`, MTU 23. **No auth/pairing write is needed** — data
streams immediately on subscribe (the app sends MD5 auth only to unlock *history*).

| Frame (TYPE SUBOP) | Field | Decode | Notes |
|---|---|---|---|
| `00 0a` | battery + charging | `pct = data[3]`; `charging = (data[2]==4)` | `00 0a 00 55` → 85 %, not charging |
| `81 0a` | session timer (s) | `u16LE @ offset 3` (`data[3:5]`) | increments 1/s |
| `81 09` | vacuum level | `data[2] + 1` → **1..9** | app adds +1 |
| `81 07` | mode | `0xFF → expression`, else `stimulation` | phaseLevel = (byte==0xFF?1:0) |
| `81 03` | session state | `data[2]`: `0=stopped 1=running 2=paused 3=starting` | raw byte |
| `86/87 17` | session summary | `u16LE @2` = record index (+ trailing flag) | triggers history read; bytes 4‑7 look like a unix ts but the app ignores them here |

Downstream (`00000002`) writes are unchanged from §6 (`81 0B`=MD5 auth, `87 09`=set‑time,
`87 10`/`86 10`=history request). These are only needed to pull stored history, not for live
monitoring.