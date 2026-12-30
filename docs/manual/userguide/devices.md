# Device Integration

`GET /api/v1/devices/catalog` lists the device types. For each it names every path by which the device's data could reach FLUCTARA, the status of that path and what it still needs. No device is hardware-qualified, and a device that cannot be connected is refused with its requirement instead of being replaced by generated data. [Devices & Hardware Integration](../api/devices.md) describes the statuses.

## Check a model before connecting

The catalogue response includes a `reference` object with schema
`fluctara.device-reference.v1`. Its `checked_on` date applies to the sources
for the listed models. Find a device type in `profiles[].devices` for the
published interface, account requirements, terms, product availability and
regions. Follow the cited sources to confirm the model and current conditions.
A shop listing does not establish compatibility.

For a BrainFlow recording, match the original integer `board_id` against
`reference.brainflow.boards`. Check `local_adapter` and `file_replay`
independently. A null `device_type` has no device card to connect. For example,
board 67 identifies a Muse S Athena recording. Selecting a Muse S Gen 2 as the
live device would use a different layout.

The reference describes the reviewed software release. To see the presets that
the local installation can open, use `DeviceOrchestrator.list_brainflow_recordings()`.
A missing driver or a different driver version can make a reader unavailable.
[Local file replay](../api/devices.md#replaying-a-recording) checks
consent separately. No file is uploaded by browsing the catalogue.

## Device status

| Status | Devices | How |
|--------|---------|-----|
| Adapter implemented, unqualified | OpenBCI Cyton, Cyton+Daisy, Ganglion, Muse 2, Muse S and Muse 2016 (each also via BLED112), Enophone, Neurosity Crown, g.tec Unicorn Hybrid Black, BrainBit (also via BLED112), Callibri Yellow (EEG, EMG, ECG), FreeEEG32, FreeEEG128, IronBCI32, NeuroPawn Knight and Knight IMU, Mentalab Explore and Explore+, Shimmer3 GSR+, Lab Streaming Layer streams | A local installation with the device attached (BrainFlow over USB, a serial port, Bluetooth or LAN; or local-network LSL outlet). |
| Adapter implemented, unqualified | Polar H10, Polar Verity Sense, generic Bluetooth SIG heart rate / PLX / thermometer, OpenBCI Cyton/Daisy/Ganglion, Muse 2/S | In Chromium, use Web Bluetooth for Polar H10 PMD (`130 Hz` ECG, Pan-Tompkins RR, causal `4 Hz` ECG-derived respiration surrogate per Moody et al. 1985 [not validated against a respiration reference], and `25/50/100/200 Hz` ACC), Polar Verity Sense PMD (`55/135 Hz` 4-channel optical PPG, quality-gated optical PPI with `[250, 2,000] ms` artefact bounds, and `52 Hz` ACC), standard Bluetooth SIG `0x180D`/`0x1822`/`0x1809`, Muse 2/S or the Ganglion. For Cyton and Cyton+Daisy, use Web Serial or WebUSB. Safari, iOS WebKit and Firefox need a local host. |
| Decoder only | Movesense HR2 and Flash | The Python decoder reads GATT SensorData Protocol frames for `125–500 Hz` ECG, HR/RR, `13–208 Hz` nine-axis motion and temperature. GSP pairing and live GSP feedback are unavailable. The HR2 also lists the standard Bluetooth Heart Rate Service. The separate Generic BLE Heart Rate control reads that service only. Compatibility with an individual unit is unverified. Check firmware and the [manufacturer’s terms](https://www.movesense.com/terms/). Movesense MD is excluded. |
| Simulated | Synthetic EEG, Synthetic Heart Rate | Generated in the server for testing; never a physical signal. |
| Not integrated | Sync-Trio, Sync-Octo, OB5000MAX, Sync-Neo, Sync-Uno, OB3000 | [Replay a local BrainFlow file](../api/devices.md#replaying-synchroni-and-ob-recordings) using its original board ID. Live connections are disabled. |
| Not integrated | EmotiBit | You can replay saved files. Live connections require a fixed BrainFlow release. |
| Not integrated | Emotiv EPOC X and Insight | Need the Emotiv Cortex app on the user's computer and an Emotiv client ID and licence. |
| Not integrated | PiEEG | The current BrainFlow driver loses the [polarity of the EEG voltages](../api/devices.md#pieeg-voltage-polarity). |
| Not integrated | ANT Neuro eego (14 amplifiers) | Voltage and impedance share rows. BrainFlow 5.24.0 also repeats [impedance row 55](../api/devices.md#ant-neuro-eego-recordings) for EE-215 and EE-225. |
| Not integrated | OYMotion gForcePro, gForceDual | The Windows driver supplies raw counts that need a verified calibration to microvolts. The [gForceDual driver](../api/devices.md#oymotion-gforce-recordings) also reads only part of a full packet. |
| Not integrated | HeartMath | Its Bluetooth profile has not been verified. |
| Not integrated | Mendi | The vendor's Bluetooth protocol is not published. |
| Adapter implemented, unqualified | Fitbit | Once the operator configures Google Health, import saved readings under Settings → Integrations → Google Health with fresh Google OAuth consent. There is no live device stream. [Google closed Fitbit Web API and Fitbit OAuth on 2026-11-02](https://developers.google.com/health/about). |
| Adapter implemented, unqualified | Oura Ring, WHOOP Band, Withings | In the built-in web app, open Settings → Integrations and select Oura, WHOOP or Withings. The operator must register each provider. Grant OAuth access and choose Sync readings after uploading to the vendor. [Saved readings](../api/wellness-tracker.md) cannot drive live feedback. |
| Adapter implemented, unqualified | Polar H10 and Polar Verity Sense (cloud) | After the operator registers an AccessLink v3 client, use Settings → Integrations → Polar in the built-in web app. Link before uploading exercises to Polar Flow. Sync imports saved sleep and exercise records. Use Web Bluetooth for live signals. |
| Not integrated | Garmin, Huawei Health, Dexcom, Terra | Vendor cloud access needs a developer application, partner approval or plan held by the operator. |
| Not integrated | Apple Watch, Samsung Health | Need an iOS or approved Android companion app; none exists. |
| Not integrated | FocusCalm, Eight Sleep, Spire, Lief, Apollo Neuro, FreeStyle Libre | No published device protocol or public data API was found. |

The Python `FitbitClient` keeps its `OAuthClient` base and credential container
for compatibility. Its address and scope strings are empty. Even a saved
token cannot enable requests. Sign-in, refresh and reads raise
`ProviderIntegrationUnavailable` locally.

The catalogue response is the authority: its `paths` carry the exact requirement for every device.

## BrainFlow recording availability

Of the 63 hardware IDs in BrainFlow 5.24.0, 28 have a local adapter and
also accept files. Another 15 accept files only. The remaining 20 have
neither path. These counts distinguish transports even when two IDs
refer to the same physical model. No adapter has hardware qualification.

Use the board ID in the acquisition log. The following IDs support
[local file playback](../api/devices.md#replaying-a-recording) only.

| Original device | Board ID |
| --- | --- |
| OpenBCI Galea | 3 |
| Ganglion WiFi, Cyton WiFi, Cyton Daisy WiFi | 4, 5, 6 respectively |
| EmotiBit | 47 |
| NTL WiFi | 50 |
| AAVAA V3 | 53 |
| Sync-Trio, Sync-Octo, OB5000MAX, Sync-Neo, Sync-Uno, OB3000 | 58 through 63 respectively |
| BioListener | 64 |
| Muse S Athena | 67 |

Playback requires an active biometric grant on a local runtime. Frames
are marked as simulated. Use `DeviceOrchestrator.list_brainflow_recordings()`
to check which files the installed SDK can read and why an ID is unavailable.
When BrainFlow is missing or its version differs from 5.24.0, the inventory
shows the required release for supported boards. Other boards retain their
individual restrictions. Notion 1 and 2 and BrainAlive lack verified units. The other unavailable
IDs are the 14 eego models, both gForce models and PiEEG.

## Connecting a Device

All requests need an account token.

**Step 1 — Browse the catalogue:**

``` bash
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/devices/catalog
```

**Step 2 — Record what the adapter discovered** (physical devices only). A physical connection needs a capability descriptor for the device, recorded with `POST /api/v1/capabilities/devices` (see [Capability Discovery](../api/capabilities.md)), and consent to device processing.

**Step 3 — Connect:**

``` bash
curl -X POST http://localhost:8000/api/v1/devices/connect \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "device_type": "muse_2",
    "discovery_device_id": "<descriptor device id>",
    "allow_unqualified_device": true
  }'
```

For Ganglion with firmware 3, select OpenBCI Ganglion (native BLE) and
enter the Bluetooth MAC address exactly as the host displays it, including
letter case. The four inputs default to EEG at 200 Hz. Assign each input
to one measurement. Native capture starts with motion disabled. Use the
separate Ganglion entry for the serial dongle or browser connection.

Check the NeuroPawn firmware and sample rate before choosing a port.
Select Knight for 21-byte packets or Knight IMU for 57-byte packets.
Both require 125 Hz. If the firmware falls back to shorter packets, use
Knight. A serial connection alone cannot confirm the format or rate.

With biometric consent, connecting enables the eight EEG inputs at
gain 12. The first ten seconds of data are discarded during setup.
Verify the actual input settings separately. The motion sensor follows
the recorder. Nine zeros together can mean the sensor is unavailable.

For Mentalab Explore (4 or 8 inputs) and Explore+ (8 or 32), check the
recorder settings before connecting. Enable all inputs at 250 Hz and pair
the legacy classic Bluetooth interface with the local computer. Enter its
MAC address. Explore Pro, BLE and USB are outside this adapter's scope.

Confirm biometric consent and the unqualified device prompt. Each input
starts as EEG. For a muscle or cardiac electrode, select EMG or ECG on
that physical row. Reapply the assignment on each connection. The motion
sensor follows the recorder wherever it is placed. Its temperature reading
describes the device.

For a Muse 2 or Muse S with a BLED112 dongle, choose `muse_2_bled` or
`muse_s_bled` and supply the dongle's `serial_port`, for example `COM7`
or `/dev/ttyACM0`. Keep only the intended headset discoverable. The
dongle driver cannot select by `mac_address`. Use one Muse dongle connection
per process. The default stream carries EEG and motion. Optical data is
available when replaying recordings that include it.

Other adapters may accept `serial_port` or `mac_address`, depending on
the transport. A device type without a local adapter answers 409 with its
requirement.

Use `true` only when you intend to allow an unqualified device. Omit the flag or
send `false` otherwise. Quoted values such as `"false"` are rejected by both
the REST and WebSocket endpoints.

For a local BrainFlow device, [ExG montage](../api/devices.md#assigning-shared-exg-rows) can assign a modality to a shared physical row for this connection. An active biometric processing grant is required before the device opens.

**Step 4 — Verify the connection:**

``` bash
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/devices/status
```

**Step 5 — Stream:**

``` python
import asyncio
import json

import websockets


async def stream_eeg(token: str) -> None:
    async with websockets.connect(f"ws://localhost:8000/ws/devices?token={token}") as ws:
        await ws.send(json.dumps({"action": "connect", "device_type": "synthetic_eeg"}))
        while True:
            data = json.loads(await ws.recv())
            if data.get("type") == "eeg_data":
                print(f"EEG: {len(data['eeg_channels'])} channels")


asyncio.run(stream_eeg("<token>"))
```

## Synthetic Device (Testing)

For development without hardware, the synthetic EEG source generates, on eight channels at 256 Hz, a sine at a chosen frequency with added noise:

``` bash
curl -X POST http://localhost:8000/api/v1/devices/connect \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"device_type": "synthetic_eeg", "eeg_frequency_hz": 10.0}'
```

`synthetic_hr` accepts `hr_bpm`. Connections report `qualification: simulated_unqualified`. The source lets the pipeline run — EVS scoring, closed-loop adaptation and session grading — without hardware, but its results describe the generator, not a person.

## Hardware v2 Integration

The v2 hardware API (`/api/v1/hardwarev2/`) lists Oura, WHOOP, Apple Watch, Garmin and Polar with what each would need. This API is separate from tracker imports. Its operations remain unavailable: connecting, readiness, recovery, Apple Watch complications and standalone sessions answer 501 and name the missing application, agreement or app.

``` bash
# Providers with their integration status and requirement
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/hardwarev2/providers

# Your stored connection for one provider, if an earlier version kept one
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/hardwarev2/status/oura
```

See [Devices & Hardware Integration](../api/devices.md) for every route.

## Smartwatch Edge Nodes

Do not treat every wearable as a uniform live sensor. Apple HealthKit, Wear OS Health Services/Health Connect, Samsung Health, Garmin, Fitbit, Oura and Polar expose different combinations of direct, platform-store and cloud paths. Permissions, background policy, user synchronisation and provider approval can change the available path.

Use the deterministic edge-sync fixture to verify local state and recovery semantics without credentials or hardware:

``` bash
fluctara edge-sync \
  --fixture tests/fixtures/edge_sync_suite_v1.json \
  --output edge-sync-receipt.json
```

The replay retains digest-only simulated metadata in a bounded buffer until explicit acknowledgement. It tests duplicate suppression, adjacent corrections, clock epochs, cursor reset and expiry. It does not qualify any watch, phone, account, firmware or provider integration. See [Smartwatch Edge Sync](../api/edge_sync.md).

## Device Bench Qualification

A physical unit earns its standing on the bench, not from the catalogue. `fluctara device-bench` records a session through the production adapter, replays it, evaluates it against a versioned procedure whose limits cite primary documents, and derives each path's qualification rung from the inventory entries and records committed under `operations/evidence/device_bench/`:

``` bash
fluctara device-bench capture --device openbci_cyton --serial-port /dev/ttyUSB0 \
  --capture-id bench.capture.cyton.0001 --duration-s 600 \
  --unit-serial "<serial on the unit>" --firmware-version v3.1.2 \
  --site-id bench.lab-1 --output /private/bench/capture-cyton-0001.json
fluctara device-bench ladder
```

Only the OpenBCI Cyton and Cyton+Daisy test-signal procedures can pass today; every other implemented path stays `incomplete` until a primary source supplies its reference. The bench qualifies the signal path only, never a person or a clinical use. See [Device Bench Qualification](../api/device_bench.md).

## Dependencies

- **BrainFlow** (`pip install brainflow`) — required for EEG devices (Muse, OpenBCI, Neurosity, Emotiv, FocusCalm)
- **Bleak** (`pip install bleak`) — required for BLE transport (Polar, Apollo Neuro)
- **httpx** (`pip install httpx`) — required for cloud API integrations (Google Health, Oura, WHOOP, Withings and Polar)

Install all device dependencies:

``` bash
pip install -e ".[devices]"
```
