<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Devices and hardware integration manual
-->

# Devices & Hardware Integration

This page documents the core device-management API (`/api/v1/devices`), the Hardware Integration v2 API (`/api/v1/hardwarev2` and its `/api/v3/hardware-v2` compatibility surface) and the wearable compatibility routes under `/api/v2`. The last two keep their request shapes but have no provider integration behind them; they say so and answer 501 where a provider would be needed.

## `/api/v1/devices` — Device Management

**Module:** `src/fluctara/api/v1/devices.py` **Prefix:** `/api/v1/devices`

Manages the lifecycle of biometric input devices (EEG headsets, HR monitors, fNIRS sensors, synthetic test sources). The `DeviceOrchestrator` singleton maintains active connections and streams data to consumers.

The catalogue selects adapter implementations only and is returned with `authority: catalogue_only`. It is not capability evidence. Physical REST and WebSocket connections require an owner-scoped descriptor recorded through the [Capability Discovery](capabilities.md) API. Synthetic devices remain explicitly `simulated_unqualified`.

### Integration status

Every catalogue entry lists `paths`: each way its data could reach FLUCTARA (`synthetic`, `brainflow_local`, `lsl_local`, `web_bluetooth`, `web_serial`, `web_usb`, `emotiv_cortex_local`, `cloud_oauth`, `vendor_sdk`, `companion_app` or `none`) with a `status` and a plain `requirement`. The entry's `integration` is its strongest path status:

- `simulated_unqualified` — a generated source for testing, never a physical signal.
- `adapter_implemented_unqualified` — code exists that can reach the device; no physical test has qualified it.
- `operator_access_required` — a client exists, but the operator must register an application, account or agreement.
- `not_integrated` — nothing can reach the device yet; the requirement says what is missing.

Polar H10 and Polar Verity Sense each list two paths. Use `web_bluetooth`
for a direct browser stream. The `cloud_oauth` path imports saved Polar
Flow records through AccessLink v3 in Settings → Integrations → Polar.
Both paths have status `adapter_implemented_unqualified`. Neither opens
a live connection on the server.

No device is `hardware_qualified`; that needs a record in the [Qualification](qualification.md) registry. `server_connectable` is true only for a `brainflow_local` or `lsl_local` adapter that a user-local runtime can open with the device attached: OpenBCI Cyton (USB dongle, serial port), OpenBCI Cyton+Daisy (16-channel USB dongle), OpenBCI Ganglion (BLE dongle or host BLE), Muse 2, Muse S and Muse 2016 (native Bluetooth or a BLED112 dongle), NeuroPawn Knight and Knight IMU (USB serial), Mentalab Explore and Explore+ (classic Bluetooth), Enophone (paired over Bluetooth first), BrainBit and Callibri Yellow (on Windows or macOS; BrainBit also through a BLED112 dongle), FreeEEG32, FreeEEG128 and IronBCI32 (serial port), Neurosity Crown (on the same network), g.tec Unicorn Hybrid Black (paired over Bluetooth; the first paired headset is opened), Shimmer3 GSR+ (the original, hardware version 3; its Bluetooth serial port; EDA only) and local-network Lab Streaming Layer (`lsl_stream`) inlets. Local hardware transports are disabled under the hosted production profile (`FLUCTARA_PRODUCTION=true` or `FLUCTARA_LOCAL_HARDWARE_ENABLED=false`), where physical opens fail closed with HTTP `409` or a WebSocket error. Every other physical type is refused with 409 and its requirements before any descriptor or consent check, and no physical type ever falls back to BrainFlow's synthetic board. A successful physical connection reports `qualification: adapter_implemented_unqualified`.

Send `openbci_ganglion_native` with `mac_address` for Ganglion firmware 3.
Omit `serial_port`. Board 46 matches the address exactly. The live driver
starts the signal stream without enabling the accelerometer. Replay retains
recorded motion channels. The adapter awaits physical qualification.

Send `neuropawn_knight` or `neuropawn_knight_imu` with the local
`serial_port`. The live connection requires biometric consent before
it opens the port. It enables inputs 1 to 8 at gain 12. Disconnecting
cancels pending commands. Replay sends no commands.

Both models use one 125 Hz preset. The two electrode status bytes
remain in the raw bench capture. The ten-second setup counts towards
the requested bench duration. Choose a longer duration to collect data.

Knight IMU adds acceleration in m/s², angular velocity in rad/s and
magnetic flux density in µT. The compact view uses g, degrees per
second and milligauss. If any sample has all nine axes at zero, the
frame keeps the raw values and marks the channels `not_reported`.
The compact view omits motion for that block and keeps the EEG.

Use `mentalab_explore_4`, `mentalab_explore_8`, `mentalab_explore_plus_8`
or `mentalab_explore_plus_32` with a paired classic Bluetooth `mac_address`
(six hexadecimal pairs separated by colons). Omit `serial_port`. Only
legacy packets with all inputs enabled at 250 Hz are supported. Verify
the settings on the unit. The driver declares its rate independently of
the measured sample timing.

The default preset carries EEG or the selected EMG and ECG rows in µV.
The 20 Hz auxiliary preset carries recorder motion. The compact projection
converts acceleration to g and angular velocity to degrees per second.
The 1 Hz ancillary preset reports `device_temperature_channels` in °C,
`light_channels` in lux and `battery_channels` as estimated percentages.
Replay uses the supplied preset files without opening a radio.

The local BrainFlow routes `muse_s_bled` and `muse_2_bled` require a
nonblank `serial_port` for the BLED112 dongle. They reject a supplied
`mac_address` because the driver cannot use it to select a headset.
For Muse S and Muse 2, the default `p21` command on either local transport
enables four EEG channels at 256 Hz and motion at 52 Hz. A recording
with an ancillary file also replays the three 64 Hz optical rows as signed
counts. This does not establish that every sensor was active during capture.

EmotiBit connections are disabled. The BrainFlow 5.24.0 driver does not
limit the size of an EmotiBit packet. REST returns HTTP 409 and WebSocket
returns an error before opening the device. File playback remains available
for recorded signals and never opens the EmotiBit network transport.

Replay, BrainFlow, LSL and browser `WebBluetooth` / `WebSerial` / `WebUSB` clients (including Chromium OpenBCI Cyton/Daisy 33-byte ADS1299 binary streams, OpenBCI Ganglion `0xFE84` 18/19-bit delta decompression, and FTDI/CP2102 WebUSB serial bridges, each reported as `adapter_implemented_unqualified` with default 10-20 `channel_map` labels) emit canonical `fluctara.frame.v1` signal frames (`1–4000 Hz`, open `measure_id` / `unit_ucum`). `BrainFlowAdapter` queries BrainFlow board descriptors dynamically across default, auxiliary and ancillary presets (`eeg`, `ppg`, `eda`, `temperature`, `accel`, `gyro` and `marker` channels), adapts its polling cadence (`6 ms` default within the bounded `4–8 ms` window at `>= 250 Hz`; configurable in `4–250 ms`), and reports `source_timestamp_ns` and `clock_drift_ns` for valid timestamp rows alongside host-monotonic receipt ticks. `LslAdapter` is wired into `DeviceOrchestrator` (`device_type: lsl_stream`), polls locally every `10 ms`, periodically samples `inlet.time_correction()` (default every `5 s`, bounded by `min(0.1, stall_timeout / 4)` s), converts remote LSL timestamps into host-monotonic nanoseconds (`TimeRole.EXPERIMENT_CORRECTED`), and records `lsl_time_correction_s` and residual `lsl_clock_uncertainty_ns` in frame provenance; opt-in local-runtime `LslStimulusOutlet` broadcasts synchronised `FluctaraStimulus` (carrier/beat/AM envelope, phase and marker code) and `FluctaraMetrics` (order parameter, trust-gate state, coherence and refusal code — omitting raw identity fields, though discoverable on the local LAN and carrying biometric-derived metrics, so account-scoped callers supply both `owner` and `biometric_consent_checker`) streams for research rigs.

On a local runtime, `LslAdapter` and `LslMarkersAdapter` open the first
stream that matches the requested type and, if supplied, the exact name.
Both comparisons are case-sensitive and run locally. Set a unique name if
several sources share a type. The adapters stop searching when they find
a match. The `resolve_timeout` setting limits discovery to five seconds by
default. Set it to a positive, finite number of seconds.

Marker streams can stay quiet between events. A missing source or a
transport failure ends reception. An invalid marker affects only that
sample. `events_rejected` counts empty channel lists, non-finite numbers
and samples too large for an event. `events_received` counts the events
passed to the receiver. Both counters cover the adapter's lifetime.
Each new connection starts its event sequence at one. Each accepted
marker keeps its own timestamp even when an earlier sample in the same
chunk was rejected. A single empty string is a marker labelled `empty`.

For direct conversion, `LslMarkersAdapter.build_marker_event` raises
`LslMarkerSampleError` (a `ValueError`) for a rejected sample. Direct
calls share the current sequence and leave the live counters unchanged.
To convert a saved marker stream, use `LslMarkerEventFactory` from
`fluctara.devices.neuro.lsl_marker_events` with the source metadata
and a distinct `epoch_id`. Pass the recorded arrival time to `build`
and supply a clock estimate only from that recording and epoch.

To select one running signal outlet, pass its instance ID to
`adapter.connect(outlet_uid=uid)`. A restart changes this ID. Synthetic
bench recordings use the ID of their own outlet so a device with the
same name and type cannot supply their samples. They require a local
runtime and validate the recording target before opening the outlet.

`LslStimulusOutlet` checks the account’s `PUR-BIOMETRIC` grant when opening and before each send. A refusal closes both streams. After a new grant, call `open()` again. For a local session without an account, omit both settings. A snapshot validates all stimulus and metric values against the float32 channel format before sending either sample. Both samples share a timestamp. The two network writes remain separate, so a transport failure can still interrupt a pair.

Every sensor frame arriving on a physical connection (including BrainFlow modalities and any LSL stream type such as `EEG`, `ExG`, `PPG`, `EDA`, `NIRS`, `Gaze` or `MoCap`, regardless of channel naming or client-supplied `frame.source.simulated`) requires an active `PUR-BIOMETRIC` grant ("Optional biometric and sensor processing") before admission or retention, and withdrawing `PUR-BIOMETRIC` or erasing the account stops physical streams and clears cached frames on both REST and WebSocket device orchestrators via `BIOMETRIC_FORGETTERS`. On `/ws/devices` (`ingest_frame`, `configure_sensor_bus`, `unplug_sensor_stream`, `sensor_bus_summary`), frames pass `AcquisitionMonitor` and `ControlTrustGate` before `SensorBusRouter` (`RustSensorProjector` / `ReferenceSensorProjector`) extracts causal phase, amplitude, quality and phase uncertainty `delta_phi = omega * sigma_tau`, routing channels into Tier-1 sub-cycle phase lock (`delta_phi <= pi/6`), Tier-2 macro adaptation (`delta_phi > pi/6`) and Tier-3 empirical `PLV`/`wPLI` shrinkage, with glitch-free hot-plug/unplug. The orchestrator's compatibility projection retains the canonical record under `frame` while mapping neural biopotentials to `eeg_channels`, auxiliary streams to `ppg_channels` / `eda_channels` / `temperature_channels` / `accel_channels` / `gyro_channels` / `marker_channels`, hardware timestamps to `source_timestamp_ns` / `clock_drift_ns`, and cardiac inter-beat intervals (`ms`/`s`) to `hr_rr_ms`. Adapter replay certification is documented in [Adapter Replay Conformance](device_conformance.md); it is not physical device qualification. Signal-path qualification of physical units on the bench, and the ladder that derives each path's rung from committed evidence, is documented in [Device Bench Qualification](device_bench.md).

Smartwatch acquisition and recovery constraints differ by platform and mode. The vendor-neutral edge-node contract, official-source matrix, bounded offline buffer and cursor replay are documented in [Smartwatch Edge Sync](edge_sync.md).

### Instrument-derived visual calibration

The authenticated `/api/v1/capabilities/visual-calibrations` collection retains immutable current revisions for display optical metrology. A submission binds its display fingerprint, exact capability revision, active qualification version, channel calibration identity, meter and meter-calibration reference, expiry, full-range luminance/CIE x-y transfer curve, refresh/VRR envelope, viewing geometry, ambient illuminance, and measurement uncertainty. The server accepts it only when the exact display exposes a current instrument-measured visual actuator and the active qualification names that actuator. A `measured_at` or `expires_at` without a UTC offset, or outside the representable UTC range, is refused with `422` naming the field.

These profiles make calibrated browser execution possible; they do not qualify a display or make a photosensitivity or exposure-safety claim. A missing, expired, stale, non-instrumented, or tuple-mismatched profile must result in no flicker output. When a bound Web Audio transport is active, photonic presentation locks to `AudioContext.getOutputTimestamp()` minus hardware `outputLatency` with a configurable cortical audiovisual phase offset (`-180°` to `+180°`), while continuous WebGPU/WebGL2 quadrature cymatic and sacred-geometry fields project palette stops onto the constant Rec.709 relative-luminance plane (`Y = 0.18`) with linear red ratio bounded below `0.80` (`<= 0.72` per ITU-R BT.1702-3 Annex 1 §2.2). Spatial-pattern photosensitivity screening (`fluctara.visualization.photosensitivity.screen_frame`, `screen`, `screen_rgb_frame_spatial`, and the matching browser guard `screenSpatialPatternFrame` / `screenRgbaFrameSpatialPattern`) scans every horizontal row and every vertical column across the whole frame together with sixteen centred diametric traverses (`k·π/16`) and three concentric azimuthal rings (`25 %`, `50 %`, `75 %` of the inscribed radius) centred on the frame midpoint (fitting centred cymatic figures while rows and columns cover off-centre gratings). Resampled radial and azimuthal traverses apply a 3-tap transverse median filter (`±1.5 px`) and 5-tap longitudinal binomial anti-aliasing, with double-angle nematic coherence and radial-spoke alignment rejecting closed-ring double counting of parallel gratings so parallel stripe counts match the true stripes in every orientation while radial pinwheels are still caught. Contrast is measured absolutely per traverse using a peak/trough Schmitt trigger requiring at least `0.10` bar-to-bar difference with the darker bar below `0.80` (`20 cd/m²` below `160 cd/m²` on a `200 cd/m²` SDR reference display per ITU-R BT.1702-3 Annex 1, Guideline 1 and informative Attachment 1; HDR displays above `160 cd/m²` require the stricter `1/17` Michelson contrast rule, which is not yet enforced here), so bright overlays elsewhere in the frame cannot mask a grating, and `lit_fraction` reports the contrast-binarised lit-bar pixel fraction rather than mean luminance (isoluminant fields with luminance range below `0.10` carry zero luminance stripe pairs). Results are evaluated against ITU-R BT.1702-3 Annex 1 Guideline 2 / Attachment 1 area and pair limits (`> 5` pairs above `25 %` oscillating or `40 %` stationary), the Epilepsy Foundation stripe-pair caps (`<= 5` oscillating, `<= 8` drifting), and the `[1.0, 8.0]` cycles-per-degree provocative grating band; pending an explicit owner policy decision between single-cycle whole-frame enforcement (which fails every delivered cymatic figure at some viewing distance) and a sustained-grating rule, `MINIMUM_PROVOCATIVE_CYCLES` currently requires five contiguous in-band cycles (matching the `> 5`-pair broadcast trigger rather than acting as a stricter independent axis below six pairs). Flash timelines are screened over every sliding 1-second window by counting pairs of opposing luminance changes (ITU-R BT.1702-3 Guideline 1): any 1-second window exceeding three flashes is refused unless the entire window belongs to one strictly periodic pulse train at or above 30 Hz on a luminance channel (`cd/m2` or `relative_luminance`). Direct repetitive flashes inside `(3, 30) Hz` fall in the primary photoparoxysmal provocation band (Fisher et al., 2005) and are refused even on harmonic displays — advisory refresh-harmonicity helpers report a power-of-two sub-3 Hz fallback (`safe_subharmonic_hz`), while protocol compilation and the calibrated browser executor fail closed rather than mutating authenticated segment schedules. Because photosensitivity is also reported up to 60–65 Hz in part of the photosensitive population (Harding & Jeavons, 1994), clearing `>= 30 Hz` is not a safety guarantee: investigational gamma programmes additionally require explicit user screening, reduced-motion opt-out, a fixed integer-multiple refresh rate, and integer-frame pulse widths (for 40 Hz: 80, 160, or 240 Hz at 50 % duty, or 120 Hz at 1/3 duty; non-harmonic 60/144 Hz and variable refresh envelopes are refused to prevent 15–25 Hz subharmonic beat aliasing).

Use `POST /api/v1/capabilities/visual-calibrations` to append or replay
a revision. `GET /api/v1/capabilities/visual-calibrations` lists the
signed-in account's current profiles. To read one of them, call
`GET /api/v1/capabilities/visual-calibrations/{profile_id}`.

### REST Endpoints

| Method | Path          | Request Model       | Description                                                                                                                                                                                                                 |
|--------|---------------|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/catalog`    | ---                 | List every catalogue device type with `category`, `board_id`, `eeg_channels`, `channel_map`, `sample_rate`, `display_name`, `integration`, `server_connectable` and `paths`. Returns `{"authority": "catalogue_only", "negotiation_required_for_physical": true, "devices": [...]}`. |
| POST   | `/connect`    | `ConnectRequest`    | Connect a synthetic source (`eeg_frequency_hz` or `hr_bpm`) or a server-connectable physical device. A physical device needs `discovery_device_id` of a present or degraded descriptor with the same `catalogue_type`, a `PUR-DEVICE` grant, and `allow_unqualified_device` for an unrecognised device; optional `serial_port` and `mac_address` reach the adapter. 402 when the plan has no room for one more device ([Device allowance](enterprise.md#device-allowance)), 409 for a device without an adapter or without a usable descriptor, 404 for an unknown descriptor, 400 when the adapter cannot open the device. |
| POST   | `/disconnect` | `DisconnectRequest` | Disconnect a device by `device_id`. Returns `{"status": "disconnected"}`. 404 if the device is not found.                                                                                                                   |
| GET    | `/status`     | ---                 | Summary of all active connections: device IDs, types, connection timestamps, and streaming state.                                                                                                                           |
| GET    | `/data`       | ---                 | Return the latest data frame from all connected devices. Fields include canonical `frame` plus compatibility `eeg_channels`, `sample_rate`, `hr_rr_ms`, and `timestamp` values, and one key per further modality (see [BrainFlow rows](#brainflow-rows)). Returns nulls when no device is streaming.  |

### Request Models

REST and WebSocket clients must send `allow_unqualified_device` as a JSON boolean
when supplied. Both transports reject strings and numeric substitutes. Synthetic
`hr_bpm` accepts a JSON number above 0 and at most 300, and `eeg_frequency_hz` one
above 0 and at most 128. Omit them or send `null` to use the defaults. Invalid
fields return HTTP 422 or a socket error before a driver starts. An account runs at
most 8 synthetic devices over REST and 8 over its sockets; one more is refused
with HTTP 400 or a socket error until another one is disconnected.

**ConnectRequest:**

``` json
{
  "device_type": "synthetic_eeg",
  "eeg_frequency_hz": 10.0
}
```

**DisconnectRequest:**

``` json
{
  "device_id": "dev_abc123"
}
```

## Bluetooth LE in Python

`fluctara.devices.wearables.ble_transport.BLETransport` uses the optional
`bleak` package. The default scanner and client use the system's Bluetooth
backend. For a supported alternative, pass its Bleak backend classes as
`scanner_backend` and `client_backend`.

`await BLETransport("Polar", "180D").scan(5.0)` selects devices whose name
contains `Polar` and whose advertisement includes the Heart Rate service.
Both filters are optional. Pass a service UUID as four or eight hexadecimal
digits, a full 128-bit UUID or an integer from the Bluetooth profiles.
For example, `BLE_DEVICE_INFO_SERVICE_UUID` in `ble_sig_profiles` selects
Device Information. The `bluetooth_uuid` helper expands numeric service
or characteristic identifiers to the full UUID strings used by Bleak.
UUID matching ignores letter case. The name filter is case-sensitive.
The device name takes precedence over
the advertised local name. An unnamed device has an empty name.
Each result contains `name`, `address` and the advertisement's `rssi` in dBm.
If a scanner is already running, pass its
`discovered_devices_and_advertisement_data` to `matching_devices` to apply
the same filters without another scan.

`await transport.connect(address)` returns the Bleak client.
The transport owns one active connection. It requests disconnection if setup
fails or is cancelled during service discovery. After a successful connection,
call `await transport.disconnect()` in a `finally` block before connecting again.

The Linux integration test runs Bleak against two software peripherals on
a private D-Bus instance. It requires `dbus-daemon` and checks discovery,
GATT reads, cancellation during setup and disconnection. It exercises
the Linux driver in software. It uses no radio and provides no evidence
of compatibility with a physical device.

## `/api/v1/hardwarev2` — Hardware Integration v2

**Module:** `src/fluctara/api/v1/hardwarev2.py` **Prefix:** `/api/v1/hardwarev2` **Service:** `src/fluctara/hardwarev2/wearables.py`

The compatibility module `src/fluctara/api/v1/hardwarev2compat.py`
also serves the hardware API under `/api/v3/hardware-v2`. Use
`POST /api/v3/hardware-v2/connect` with the provider in the body,
`DELETE /api/v3/hardware-v2/disconnect/{provider}` to disconnect and
`GET /api/v3/hardware-v2/status` for the overall status. Both versions
share one store and take the account from the token. They ignore a
`user_id` supplied in the body or query.

These hardware routes have no Oura, WHOOP, Garmin, Polar AccessLink or
HealthKit client, watchOS app or standalone recorder. The wellness tracker
imports saved records from Oura, WHOOP, Withings and Polar separately. Linking a
tracker account does not enable hardware readiness or recovery routes.
Earlier versions accepted any string as an access token, reported the provider as connected, returned readiness and recovery values derived from a hash of the user id and the date, and listed a fixed `accuracy` for each provider; none of that came from a device.

### REST Endpoints

| Method | Path | Request Model | Description |
|--------|------|---------------|-------------|
| GET    | `/providers` | --- | The five providers with `name`, `features` (what the vendor offers), `auth_method`, and the hardware API's `integration` and `requirement`. |
| POST   | `/providers/{provider}/connect` | `ConnectRequest` | 501. The token is not verified, stored or echoed. An unknown provider is 404. |
| POST   | `/providers/{provider}/disconnect` | --- | Marks a connection stored by an earlier version as `disconnected`; 404 if none is stored. |
| GET    | `/status/{provider}` | --- | `not_connected`, or a stored connection with `status: unverified` (stored as connected, never checked) or `disconnected`; always with `integration` and `requirement`. An unknown provider is 404. |
| GET    | `/oura/readiness` | --- | 501; no Oura data is read. |
| GET    | `/whoop/recovery` | --- | 501; no WHOOP data is read. |
| POST   | `/apple-watch/complication` | `ComplicationRequest` | 400 for a `complication_type` other than `hrv_gauge`, `readiness_ring`, `strain_bar`, `recovery_score` or `sleep_quality`; otherwise 501, because complications need a FLUCTARA watchOS app. |
| POST   | `/standalone-session` | `StandaloneSessionRequest` | 501; nothing would record the session. Record devices through `/api/v1/devices`. |
| GET    | `/standalone-session/{session_id}` | --- | A session stored by an earlier version, reported with `status: not_recording` and `recording: false`; another account's or a missing session is 404. |

A 501 body has the form shown in the `/api/v2` section below, with `provider` set to the provider, `apple_watch` or `standalone_recorder`. The operator dashboard's Wearables v2 panel shows the same status and requirement per provider and offers only the disconnect of a stored connection.

### Request Models

**ConnectRequest (hardwarev2):** on `/api/v3/hardware-v2/connect` the body also carries `provider`.

``` json
{
  "access_token": "provider_access_token",
  "refresh_token": "provider_refresh_token"
}
```

**ComplicationRequest:**

``` json
{
  "complication_type": "hrv_gauge",
  "data_source": "oura"
}
```

**StandaloneSessionRequest:**

``` json
{
  "device_type": "polar_h10",
  "config": {"sample_rate_hz": 130}
}
```

## `/api/v2` — Wearable compatibility routes

**Module:** `src/fluctara/api/v1/wearablescompat/` **Service:** `src/fluctara/devices/wearables_compat.py`, with one bridge per provider in `src/fluctara/devices/wearables_compat_bridges/`

These routes keep the request shapes of the standalone wearable bridge. Every route needs an authenticated account except `GET /api/v2/terra/providers` and the signed `POST /api/v2/terra/webhook`. These bridge routes cannot reach a vendor account. Tracker imports use separate provider clients.

Status counts belong to the signed-in account. `GET /api/v2/apple-watch/status` counts its registered devices and running sessions. `GET /api/v2/wearables/status` counts its connected Garmin and WHOOP providers. On `GET /api/v2/terra/status`, `connected_users` counts the Terra connections listed for that account by `GET /api/v2/terra/users`. A query parameter cannot select another account.

| Prefix | What works | What is refused |
|--------|------------|-----------------|
| `/api/v2/apple-watch` | Watches and HealthKit samples reported by a companion app; sessions and summaries computed from those samples. `POST /healthkit/push` validates heart rate and RR samples before storing or streaming any part of a batch. A non-numeric or non-finite reading returns 400 and leaves the batch unapplied. Both live sessions and daily summaries use the first non-null value, including zero, in this order for heart rate (`heart_rate`, `hr_bpm`, `value`) and RR intervals (`hr_rr_ms`, `rr_ms`, `value`). Numeric strings are accepted. Booleans and empty strings are invalid. `POST /healthkit/sync` counts retained samples from the last `days_back` days (1 to 90, default 7). Both ends of the returned UTC interval count. Heart rate and RR timestamps use ISO 8601. A missing timestamp defaults to receipt time. A timestamp without an offset means UTC. Invalid timestamps reject the batch with 400. Older records with unreadable timestamps are excluded from both counts and daily summaries. The daily summary converts offsets to UTC before selecting a calendar day. `GET /daily-summary` takes a `date`, by default the current UTC day. `POST /connect-simulated` creates one separate watch marked `simulated: true` per account and returns it on subsequent calls. Companion watches keep their registration and session history. `POST /register` returns 409 if the device ID belongs to the simulator. | --- |
| `/api/v2/wearables` (Garmin, WHOOP) | `POST /connect-simulated`; stress, recovery, sleep, activity, strain and readiness then return generated values, each entry and summary marked `simulated: true`. | `GET /auth-url` and `POST /auth/callback` answer 501; no token is created. An unknown provider is 400. |
| `/api/v2/huawei` | `POST /connect-simulated`; the data routes then return generated values marked `simulated: true`. | `GET /auth-url` and `POST /auth/callback` answer 501. |
| `/api/v2/terra` | `POST /connect/simulated` creates a simulated Terra user owned by the caller; its data routes return generated values marked `simulated: true` for an inclusive date range of up to 90 days. Each signed `auth` event establishes a connection and checks the incoming account's `PUR-BIOMETRIC` choice before storing the event. A change of owner removes previous events. Readings require an established connection and the owner's consent. A reading received before linking, with a conflicting account, or during a replacement that invalidates its consent check returns `retained: false`. Matching `deauth` and `access_revoked` events remove the connection and its readings. `GET /status` reports `simulated_only`. | `POST /connect/widget` answers 501 and returns no widget URL. Data routes for a user added by a real webhook answer 501, because nothing can read that user's data. A date range spanning more than 90 days answers 400. |
| `/api/v2/emotibit` | A simulated EmotiBit only (`POST /connect/simulated`); snapshots and signal views are generated, and `GET /discover` lists it with `ip_address: null`. | --- |
| `/api/v2/dexcom` | `GET /status` reports `connected: false` with the requirement; `POST /disconnect` succeeds and changes nothing. | `POST /connect`, `GET /current`, `GET /readings` and both polling routes answer 501. The connect route reads no body, so a Dexcom user name or password is never accepted, logged or stored. |

A refusal has status 501 and this body; it names no credential or user value:

``` json
{
  "detail": "Provider sign-in is not integrated for garmin. Needs Garmin Health API partner approval for the operator.",
  "provider": "garmin",
  "integration": "not_integrated",
  "requirement": "Needs Garmin Health API partner approval for the operator."
}
```

Without a connection, Garmin stress and WHOOP strain, the Huawei data routes and the EmotiBit views answer 400, while recovery, sleep and activity return an empty list. Sessions, Terra users and EmotiBit devices of another account answer exactly like missing ones.

**Apple Watch averages.** Session and daily reports use the same mean for
heart rate and RR intervals. When the sum overflows or the values have
opposite signs, the service recomputes the mean using an exact sum.
Missing readings still produce `null` for the corresponding average.

**Apple Watch erasure.** While biometric erasure is pending for the signed-in
account, watch status, HealthKit sync, session state, session stop and the
daily summary return HTTP 503 with `consent_cleanup_pending`. Retry after
the interval in `Retry-After`. Registration and the device list remain
available. After erasure, a request to stop a deleted session returns 404.

**Biometric choice.** Heart rates and RR intervals are biometric, so `POST /api/v2/apple-watch/healthkit/push` and `POST /api/v2/apple-watch/session/start` need the explicit `PUR-BIOMETRIC` choice and otherwise answer 403 `privacy_choice_required` (reason `missing_grant`); registering a watch does not. Withdrawing `PUR-BIOMETRIC` drops the account's pushed samples, its watch sessions with their readings and the Terra events retained for its connections; registered watches and provider connections stay. Until 2026-11-19 pushed samples and every verified Terra webhook were kept without the choice, and a `deauth` left the connection's retained events in memory where no export or erasure could reach them. The simulated providers generate their values from a seed and hold no person's readings.

## `/api/v2/eeg` — Simulated EEG sessions

**Modules:** `src/fluctara/api/v1/eeg.py`, `src/fluctara/api/v1/eeg_compat.py`

`GET /devices` lists `simulated` first and then every catalogued EEG device with its `integration` and `connects_here`. Only `simulated` (the catalogue's `synthetic_eeg`) connects on this route; a physical EEG type answers 501 with this route's limit and the catalogue requirement, and an unknown type answers 400. Physical EEG connects through `/api/v1/devices` and streams over `/ws/devices`.

A session generates a signal at its `target_frequency` (default 10 Hz) with a 10 Hz component and a harmonic, and analyses it with a Hann-windowed 256-sample spectrum at 256 Hz. Band powers, peak frequency, dominant band and `entrainment_ratio` therefore describe the generator, not a person; every snapshot, summary and stop answer carries `simulated: true` and that `basis`. Without the Rust engine the same spectrum is computed in Python and matches the engine to within 1e-9 relative. Earlier versions connected any catalogued EEG type, labelled the generated signal with that device's name, and without the engine reported band powers from a curve centred on the target and the target itself as the peak.

Band powers use the five contiguous bands `GET /bands` lists — delta [0.5, 4), theta [4, 8), alpha [8, 13), beta [13, 30), gamma [30, 100] Hz, a bin on a shared edge in the upper band — and add `smr`, the 12–15 Hz sub-band, which overlaps alpha and beta and is not part of the total or the dominant band. Until 2026-09-15 the engine's beta started at 15 Hz, so power between 13 and 15 Hz counted in no band.

## Glucose (CGM) routes

**Modules:** `src/fluctara/api/v1/cgmreports.py`, `src/fluctara/api/v1/cgmcompat.py`, `src/fluctara/api/v1/cgmreportcompat.py`, `src/fluctara/devices/metabolic/cgm_reports.py`

No glucose sensor is integrated (Dexcom and FreeStyle Libre need operator applications; see the catalogue). Every value on these routes is either supplied by the caller or explicitly simulated.

| Prefix | Behaviour |
|--------|-----------|
| `/api/v1/cgm` | `POST /adaptation` applies the protocol rule (pause below 70 mg/dL, shift to alpha above 180 mg/dL, otherwise continue) to `glucose_mg_dl` and optional `trend` in the request body (since 2026-11-21 the reading no longer travels in the query string, where proxies and access logs keep it; `GET` answers 405) — a reading needs the explicit `PUR-BIOMETRIC` choice —, answering `source: caller_supplied`, the reading's `glucose_range` (`below_range`, `in_range`, `above_range`), the rule's `protocol_action` and `recommendation`, and `basis` (the 70 and 180 mg/dL bounds come from the International Consensus on Time in Range; the actions are this application's rule, not medical guidance); without `glucose_mg_dl` it answers 501. `POST /demo-readings` returns a fixed demonstration day of 96 readings marked `simulated: true`. `POST /summary`, `/hourly` and `/export/csv` work on the readings in the request; each reading needs a finite `value_mg_dl` (422 otherwise). Glucose readings are biometric, so the three need the explicit `PUR-BIOMETRIC` choice (403 `privacy_choice_required` without it, since 2026-11-21; a refused export charges no export unit). The hourly profile reports `null` for an hour without readings and skips a timestamp without an hour 00–23. The CSV export quotes text and prefixes cells that start with `=`, `+`, `-`, `@`, tab or carriage return with an apostrophe. |
| `/api/v2/cgm` | Nothing exists until `POST /connect/simulated`, which adds 24 hours of 5-minute readings marked `simulated: true`; `POST /disconnect` discards them. Views of the stream say `simulated: true`: `statistics` reports the glucose management indicator (`gmi_percent` = 3.31 + 0.02392 × mean mg/dL), `agp` groups the readings by their hour in the IANA time zone `tz` (default `UTC`; an unknown zone is 422), computes each hour's median and quartiles, and reports `time_zone` and the stream's actual span in `agp_window_days`; `chart` filters by `hours`; `daily-report` covers the last 288 readings, names their first and last UTC instants in `window_start` and `window_end`, and reports `time_in_range_pct: null` without readings. `GET /patterns` answers 501. |
| `/api/v2/cgm-report` | `GET /generate` answers 501, because the account has no readings. `POST /generate-from-data` builds the HTML or JSON report from the readings sent, escaping every value in HTML; the readings need the explicit `PUR-BIOMETRIC` choice (since 2026-11-21; a refused report charges no export unit); `GET /status` reports `account_readings_available: false`. |

Earlier versions generated a glucose trace on the first read of `/api/v2/cgm` even without a connection and served it as the account's data, drew the AGP curves from fixed sines, reported an estimated A1c from an unsourced formula, returned fixed "detected" patterns with made-up confidences, drew a random glucose value on every `/adaptation` request and reported hypoglycaemia or hyperglycaemia from it, and built `/api/v2/cgm-report/generate` from a synthetic trace labelled `dexcom_g7`.

## The adapter layer refuses too

The routes above refuse operations on devices the catalogue records as unreachable, and the adapter classes behind them refuse for themselves, so a future caller cannot reach hardware claims by going around a route.

- A BrainFlow adapter opens a board only when the catalogue records a local BrainFlow path for that device. BrainFlow reads board `-1` as its synthetic board, so without the guard a device whose entry carries no board — FocusCalm, for one — would have streamed generated samples under its own name.
- When a local BrainFlow adapter opens the SDK's synthetic board (ID `-1`),
  the connection reports `simulated_unqualified`. Frames retain their board
  timestamps and source kind, carry `source.simulated: true` and use the
  simulation clock. The same applies to frames rebuilt from a bench capture.
  The ID has this meaning only on the BrainFlow path. It does not make a
  local LSL inlet simulated.
- When a device disconnects, loses its transport or stops on withdrawal, the attached closed-loop coordinator releases each sensor stream that has lost its last contributing connection. This covers all recording presets and admitted frames from local bridges. A refused frame does not establish a new contribution. Unplugging clears the live projection, EEG window and EVS stream. Decision receipts remain available. Changing coordinators also retires the previous coordinator's device streams.
- A stream that dies ends instead of freezing (since 2026-11-25). When a BrainFlow board's transport fails while streaming (a USB or radio drop, or its session released), the adapter marks itself disconnected and reports the loss once. The orchestrator then drops the connection and its latest sample, so neither the device status nor the latest reading shows it and `/ws/devices` stops sending its frames; it unplugs the stream from the closed-loop coordinator, which zeroes any Kuramoto slots bound to it; and it records the loss for the device's owner. This holds from the stream's first poll, and a board whose stream fails to start is released and its connect fails. Reconnecting is an explicit connect. The LSL adapter, not yet behind a route, opens its inlet without automatic recovery and ends the same way when its source vanishes or the stream stays silent past its stall bound (2 s by default); a stream without a positive, finite nominal sample rate is refused at connect, since canonical frames need one.
- `ApolloNeuroAdapter` publishes the band's modes and refuses to connect or to deliver one: the band takes vibration patterns over a protocol it does not publish.
- EmotiBit and Spire convert payloads received elsewhere. Mendi and Emotiv expose local session controls. None of these four classes opens a device link. Calling `stop_stream()` releases the subscriber and preserves the current session state. Calling `close_session()` also ends the session. After reopening, call `start_stream(callback)` to receive subsequent payloads. A delivery already in progress can finish with its original subscriber.

## BrainFlow rows

**Sample timing.** Each preset has its own clock. The adapter checks every
timestamp in a block and compares the first one with the previous block's
last valid time. Equal times are allowed. A backwards step adds one
`source_timestamp_non_monotonic` warning. The frame still carries its
original first and last times. Drift is measured from the end of the
first valid block, relative to the host's monotonic clock.

A negative, non-finite or unrepresentable time anywhere in a block adds
`source_timestamp_invalid`. That frame keeps its samples and sequence
but omits source timing and drift. The next block uses the last valid
clock reading. Live sessions and recorded captures apply the same checks.

**Electrode sites of fixed-montage boards** (since 2026-12-06). The EEG channels of the boards whose montage the hardware
fixes carry their electrode site as the frame's `body_site` (`placement: device_fixed_montage`), in row order:

- Muse 2 and Muse S, also over BLED, and Muse S Athena recordings: `TP9, AF7, AF8, TP10`;
- Crown: `CP3, C3, F5, PO3, PO4, F6, C4, CP4`;
- Unicorn: `Fz, C3, Cz, C4, Pz, PO7, Oz, PO8`.

The sites are cited from BrainFlow 5.24.0's board descriptions (`brainflow_boards.cpp`, commit 915009af) as
`FIXED_MONTAGE_EEG_SITES`, and a test pins them to the installed audited release.

- **A mismatched descriptor.** A descriptor whose EEG row count differs from the cited montage gets no sites.
- **User-wired boards.** Cyton and Cyton Daisy list only OpenBCI's default montage, because the user places the
  electrodes; their channels carry no site until the user declares a montage.

The BrainFlow adapter reads each board's rows from BrainFlow's own descriptor, preset by preset (since 2026-12-05 for the rows below the first table row).

| Descriptor key | Measure | Unit | Compatibility key |
|---|---|---|---|
| `eeg_channels` | `eeg.potential` | µV | `eeg_channels` |
| `emg_channels` | `emg.potential` | µV | `emg_channels` |
| `ecg_channels` | `ecg.potential` | µV | `ecg_channels` |
| `eog_channels` | `eog.potential` | µV | `eog_channels` |
| `resistance_channels` (cited boards only) | `electrode.impedance` | kΩ | `impedance_channels` |
| `battery_channel` (cited boards only) | `device.battery_charge` | % | `battery_channels` |

- **ExG units.** BrainFlow returns ExG rows in microvolts "wherever possible" (BrainFlow 5.24.0, `docs/DataFormatDesc.rst:9`).
- **Shared ExG rows.** BrainFlow lists one physical row under several ExG keys when the electrode's use depends on where it is placed (Cyton, Explore, FreeEEG, the synthetic board). By default such a row is EEG, the first key that names it. A [connection montage](#assigning-shared-exg-rows) can select another advertised modality. A row only one key lists keeps that key's modality (Galea's EMG and EOG rows, Callibri's ECG rows).
- **Impedance and battery units** differ by board, so a row streams only where a primary source states its unit:

  | Board | Row | Unit | Source |
  |---|---|---|---|
  | Ganglion (dongle, native, WiFi) | impedance | kΩ | Ganglion firmware 3.0.2 (`OpenBCI_Ganglion_Library.cpp:440-441`, `:446-460`, `:496-506`) and BrainFlow's Ganglion drivers |
  | EmotiBit | battery | % | BrainFlow `emotibit/emotibit.cpp:364-366`, the `B%` battery-percent tag |
  | Mentalab Explore and Explore+ | battery | % | BrainFlow `mentalab/explore.cpp:483-516` estimates charge from voltage |
  | Muse S Athena | battery | % | BrainFlow `muse/muse_athena.cpp:752-754`, `MUSE_ATHENA_BATTERY_PERCENT_SCALE_FACTOR` |
  | g.tec Unicorn Hybrid Black | battery | % | **vendor statement**: g.tec's [channel list](https://github.com/unicorn-bi/Unicorn-Recorder-Hybrid-Black/blob/476f06b1bc4e15488962169e4d1863bfee9f1faa/README.md) (commit `476f06b1`, retrieved 2026-12-05) gives "Battery Level in percent"; BrainFlow `gtec/unicorn_board.cpp:198-199` copies it |

  - Every other impedance or battery row is refused and listed in the adapter's `refused_rows` with the reason `unit_not_cited`. This covers the synthetic board's generated values and ANT Neuro's impedance.
  - The adapter module records the exact driver lines for each unit.
- **Unmeasured values.** These drivers write 0 until the device first reports (Ganglion until an impedance check measures the electrode). The samples keep the value the board sent, and the frame marks the channel `not_reported`, severity `warning`, with the count of such samples. An unmeasured electrode never reads as perfect contact.
  - Shimmer3 writes 0 µS where its GSR range is invalid or its conversion is not positive (BrainFlow `shimmer/shimmer3.cpp:721-724`, `:737-738`). Those samples are marked `not_reported` in the same way; a positive conductance is never marked.
  - The mark is a `warning` because the acquisition monitor reads any `invalid` mark as making the whole frame untrusted. These rows share a frame with measured channels (a Ganglion's EEG, an EmotiBit's EDA), which must stay usable for the closed loop.
- **Boards with nothing to stream.** A board whose descriptor maps no row the adapter can stream is refused at connect with `DeviceHasNoStreamError`, a `DeviceNotIntegratedError`. It is never opened as an empty stream.

### Audited units of the catalogued boards

The catalogued BrainFlow boards stream a row only in a unit an audit proved (since 2026-12-05). The audit read each conversion in BrainFlow 5.24.0 (commit `915009af`) and, for EmotiBit, in its firmware (`EmotiBit_FeatherWing`, commit `2b5eeae4`). The adapter module records each citation (`CATALOGUED_ROW_CITATIONS`), with its kind, source and file lines.

| Board | Row | Unit | Kind of source | Where the unit comes from |
|---|---|---|---|---|
| NeuroPawn Knight and Knight IMU | EEG | µV | library code | BrainFlow `neuropawn/inc/knight_base.h:42-43` scales signed counts at gain 12 |
| NeuroPawn Knight IMU | acceleration, angular velocity, magnetic field | m/s², rad/s, µT | **vendor statement** | [NeuroPawn IMU packet](https://docs.neuropawn.tech/knight-board/data-format/) bytes 20–55, retrieved 2026-12-25 |
| Mentalab Explore and Explore+ | ExG, acceleration, rotation, magnetic field | µV, milli-g, millidegrees/s, mG | library code | [BrainFlow legacy packet conversion](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/mentalab/explore.cpp#L307-L460) |
| Mentalab Explore and Explore+ | recorder temperature, light | °C, lx | library code | [Mentalab environment packet](https://github.com/Mentalab-hub/explorematlab/blob/fcb21c54ab12c6122c92adaa5fb5b3db867da43b/api/parser/parseBtPacket.m#L53-L63) |
| Cyton, Cyton Daisy | EEG | µV | library code | BrainFlow scales the ADS1299 counts by its 4.5 V reference and gain |
| Cyton, Cyton Daisy | accelerometer | g | library code | BrainFlow scales by 0.002/16 g per count; the Daisy averages each pair of samples |
| Ganglion (dongle) | EEG, accelerometer | µV, g | library code | BrainFlow's Ganglion scale factors |
| Ganglion (native BLE) | EEG, recorded acceleration | µV, g | library code | BrainFlow 5.24.0 `openbci/inc/ganglion_native.h:118-119` and `openbci/ganglion_native.cpp:625-687`, [OpenBCI firmware 3.0.2 packet encoding](https://github.com/OpenBCI/OpenBCI_Ganglion_Library/blob/b6058e62ac8242ac8051e50d45a9db59d3aa1bfc/OpenBCI_Ganglion_Library.cpp#L178-L191) (checked 2026-12-25 UTC) |
| Muse 2, Muse S (native and BLED112) | EEG, accelerometer, gyroscope | µV, g, deg/s | library code | BrainFlow's Muse scale factors |
| Muse 2, Muse S (native and BLED112 recordings) | PPG | 1 (raw optical counts) | library code | BrainFlow stores the raw 24-bit counts unscaled |
| Neurosity Crown | EEG | µV | **vendor statement** | Neurosity's [developer guide](https://neurosity.co/guides/best-developer-use-cases-neurosity-sdk) (retrieved 2026-12-05) lists the raw EEG stream, `.brainwaves('raw')`, as "Microvolt readings from 8 channels"; BrainFlow passes the values on unscaled |
| EmotiBit | accelerometer, gyroscope, EDA, temperature, PPG | g, deg/s, µS, °C, 1 (raw) | library code | EmotiBit's firmware labels each stream's unit; BrainFlow maps its tags to the rows unscaled |
| g.tec Unicorn Hybrid Black | EEG, accelerometer, gyroscope | µV, g, deg/s | **vendor statement** | g.tec's [channel list](https://github.com/unicorn-bi/Unicorn-Recorder-Hybrid-Black/blob/476f06b1bc4e15488962169e4d1863bfee9f1faa/README.md) (commit `476f06b1`, retrieved 2026-12-05): "EEG channel 1 in microvolts", "Accelerometer X in g", "Gyroscope X in deg/s"; BrainFlow copies g.tec's values unscaled |
| Shimmer3 GSR+ | EDA | µS | library code | BrainFlow converts the GSR counts with a fit per GSR range |
| every board | marker | 1 | library code | the value the caller inserts |

- **The Crown's unit is Neurosity's statement.** No code we can read converts the Crown's values: the headset sends them, and BrainFlow copies them. The microvolt unit is therefore the vendor's published statement, not a conversion we verified.
- **An uncited row is refused.** A row of a catalogued board with no citation does not stream. It is listed in the adapter's `refused_rows` with the reason `raw_counts_uncalibrated`. Shimmer3 GSR+ refuses its accelerometer, gyroscope, temperature and ECG rows this way, because BrainFlow stores them as raw ADC counts (`shimmer/shimmer3.cpp:775-797`, `:823`, `:833-848`). Its battery row is raw VBATT counts and is refused as `unit_not_cited`. No row of the other catalogued boards is refused.
- **The Unicorn's units are g.tec's statement.** g.tec's library delivers the values and BrainFlow copies them, so no code we can read converts them.
- **Device selection.** BrainFlow opens the first paired Unicorn; choosing one headset among several (by serial number) is not supported yet. A Shimmer3 GSR+ is opened through the serial port given at connect.
- **Shimmer3R is refused.** BrainFlow 5.24.0 reads the unit's hardware version and opens only the original Shimmer3 (version 3). It refuses the current Shimmer3R (version 10) with `BOARD_NOT_READY_ERROR` (`shimmer/shimmer3.cpp:450-465`). BrainFlow returns that code for other not-ready causes too, so the adapter cannot name this one separately: a Shimmer3R simply fails to connect.
- **A new catalogued board needs its own audit.** The test suite fails if a catalogued board has no audited table.
- **Version gate (intentional).** The audit holds for one BrainFlow release, `AUDITED_BRAINFLOW_VERSION` (5.24.0), because a driver can change its scaling between releases. The following checks keep the units tied to that release.
  - **Install.** The `devices` extra pins `brainflow==5.24.0`, so a normal install gets the audited release.
  - **Native library.** The Python package can report the audited version even if its native `BoardController` library is missing. In that case the recording inventory offers no presets, and connection, bench recording and replay fail before opening a board. Reinstall the `devices` extra with the native library for your platform.
  - **Hardware units.** Every hardware preset in the pinned SDK needs audited units, even for offline recordings. Without them, descriptor parsing returns `None` and preset discovery skips that preset. For example, [BrainAlive writes accelerometer counts](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainalive/brainalive.cpp#L414-L427) without converting them to g. Pass the original board ID to `parse_brainflow_descriptor` for named hardware. A missing or conflicting ID returns `None` even if the row count matches another model. The parser checks the preset, name, row count and sampling rate before choosing units. The synthetic board, anonymous descriptors and custom models with independent names retain the generic table.
  - **Runtime.** If the driver loads but its version is unknown or differs from the audited release, no catalogued board opens. The adapter raises `BrainFlowVersionUnauditedError` (a `DeviceHasNoStreamError` with reason `brainflow_version_unaudited`). Its message names the audited release and either reports the installed release or says that the version is unknown. REST returns this message with HTTP 400 and WebSocket sends it in an error frame. If the driver itself cannot load, REST returns HTTP 503 and both interfaces keep the installation details in the server log. The installed version is read once, when the adapter module is imported (`INSTALLED_BRAINFLOW_VERSION`); the checks take it as the default of an explicit `installed_version` argument.
  - **Tests.** A test fails if the installed BrainFlow, or the pin in any lock file, differs from the audited release. The lock files are found by their content.

  A BrainFlow upgrade is therefore a deliberate re-audit of the table.

> Automatic phase projection excludes electrode impedance, battery charge or level, event markers,
> unassigned auxiliary ExG inputs and raw optical counts labelled `optical.count`.
> The original frame retains those channels. Explicit channel configuration can still request projection
> for a channel at its existing index.

### ANT Neuro eego recordings

All 14 eego models remain unavailable for recording and playback.
The [BrainFlow driver](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/ant_neuro/ant_neuro.cpp#L318-L373)
uses the same matrix rows for voltages and impedances. The file alone
does not identify the acquisition mode.

Two models also share a row numbering problem. The BrainFlow 5.24.0
descriptors for [EE-215](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L561-L575)
and [EE-225](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L629-L643)
list impedance row 55 twice (checked 2026-12-26). Each list has 67
positions for 66 distinct rows. If 64 reference inputs precede the
impedance reference and ground, the driver selects rows 64 and 89.
Row 64 already holds an input. Removing the duplicate from the list
after acquisition cannot restore an overwritten sample. Verify the
mode and channel sequence against the acquisition log before interpreting
a file.

### OYMotion gForce recordings

BrainFlow 5.24.0 lists both [Windows drivers](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/docs/SupportedBoards.rst#L644-L691)
at the raw ADC stage. Neither model has a verified conversion to microvolts
in Fluctara. Recording and playback remain unavailable.

The [OYMotion SDK manual](https://developer.oymotion.com/SDK/gForceSDK/)
specifies two bytes per channel at 12 bits. The [gForceDual configuration](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/gForceSDKCXX/src/inc/gforce_handle.h#L49-L54)
requests 32 bytes for two channels. A full payload therefore holds eight
sample pairs. The wrapper divides 32 by the [ADC resolution](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/gForceSDKCXX/src/inc/gforce_handle.h#L245)
using integer division. The [read loop](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/gForceSDKCXX/src/inc/gforce_handle.h#L211-L230) consumes two
pairs, or eight bytes. It also advances the sample counter once before
the loop and once per pair. A gap in this counter alone cannot establish
radio packet loss. The [gForcePro loop](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/gForceSDKCXX/src/inc/gforce_handle.h#L189-L205) reads eight
sets of eight channels from 128 bytes. These are source checks from
2026-12-26. Actual packet lengths and timing still need hardware checks.

### PiEEG voltage polarity

The [PiEEG driver](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/pieeg/pieeg_board.cpp#L258-L269)
in BrainFlow 5.24.0 maps distinct inputs to the same value. For example,
the 24-bit codes `0x000001` and `0xFFFFFD` represent +1 and −3. The driver
subtracts the second code from 16,777,214 and leaves the first unchanged.
Both yield 1 before scaling. A saved value alone cannot recover the sign.
Recording and playback remain unavailable for board 56.

### Identifying recordings from other BrainFlow boards

Use this table to identify a file by the default preset of its source board.
None of these IDs supports a live connection. Row numbers are indices
in the BrainFlow matrix. A shared ECG row uses the same physical input as EEG.
The rate describes the preset and does not establish the timing of a recording.

| ID | BrainFlow name | Hz | EEG rows | ECG rows | Descriptor checked |
|----|----------------|----|----------|----------|--------------------|
| 3 | Galea | 250 | 9–24 | — | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L187-L200) |
| 4 | GanglionWifi | 1600 | 1–4 | 1–4 (shared) | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L218-L234) |
| 5 | CytonWifi | 1000 | 1–8 | 1–8 (shared) | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L235-L250) |
| 6 | CytonDaisyWifi | 1000 | 1–16 | 1–16 (shared) | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L251-L266) |
| 13 | NotionOSC1 | 250 | 1–8 | — | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L325-L336) |
| 14 | NotionOSC2 | 250 | 1–8 | — | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L337-L348) |
| 40 | BrainAlive | 250 | 1–8 | — | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L724-L736) |
| 50 | NtlWifi | 250 | 1–8 | 1–8 (shared) | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L906-L923) |
| 53 | AAVAA V3 | 50 | 1–8 | 1–8 (shared) | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L949-L965) |
| 58 | Sync-Trio | 250 | 1–2 | 3 | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1061-L1070) |
| 59 | Sync-Octo | 250 | 1–7 | 8 | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1071-L1080) |
| 60 | OB5000MAX | 250 | 1–8 | — | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1081-L1089) |
| 61 | Sync-Neo | 250 | 1–8 | — | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1090-L1098) |
| 62 | Sync-Uno | 250 | 1 | — | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1099-L1107) |
| 63 | OB3000 | 500 | 1–23 | 24 | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1108-L1117) |
| 64 | BioListener | 500 | 1–8 | 1–8 (shared) | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1118-L1131) |
| 67 | MuseAthena | 256 | 1–4 | — | [2026-12-26](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1169-L1180) |

#### Local playback by board ID

For the following eight boards outside the catalogue, pass the numeric
BrainFlow ID and the recorded files directly to `BrainFlowAdapter`.
No live connection is available by ID. Use the recording log to identify
the board. Different devices can have files of the same width.

| Board ID | Model | File presets |
| --- | --- | --- |
| 3 | Galea | 0 and optional 1 (EDA voltage and optical counts) |
| 4 | Ganglion WiFi | 0 |
| 5 | Cyton WiFi | 0 |
| 6 | Cyton Daisy WiFi | 0 |
| 50 | NTL WiFi | 0 |
| 53 | AAVAA V3 | 0 |
| 64 | BioListener | 0 and optional 1 (motion and battery) |
| 67 | MuseAthena | 0 and optional 1 (motion) and 2 (optical counts and battery) |

```python
from pathlib import Path

from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter, BrainFlowPlayback

reader = BrainFlowAdapter(53, playback=BrainFlowPlayback({0: Path("aavaa.tsv")}))
reader.connect()
try:
    print(reader.stream_ids, reader.refused_rows)
finally:
    reader.disconnect()
```

Each ID requires a default file. The adapter rejects any additional
preset without an audit, even when the default file alone would work.
The model comes from the selected board. For example, AAVAA frames carry
`source_id` equal to `brainflow:recording:53` and `simulated` equal to
`true`. These IDs add no server connection or catalogue alias.

**Muse S Athena recordings.** Board 67 accepts files only. The
[manufacturer's specifications](https://choosemuse.com/products/muse-s-athena)
and the [BrainFlow 5.24.0 decoder](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/muse/muse_athena.cpp#L766-L876)
identify three streams (checked 2026-12-26).

- At 256 Hz the first four EEG rows carry TP9, AF7, AF8 and TP10.
  Rows 5–8 carry auxiliary inputs in microvolts under `exg_aux_channels`.
  Four-input packets leave these rows at zero.
- At 52 Hz rows 1–3 carry acceleration in g and rows 4–6 carry angular
  velocity in degrees per second. Keep the signs and values in the file.
  The [driver factors](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/muse/inc/muse_athena_constants.h#L12-L17)
  are 1/16384 and −0.007476806640625 respectively. The gyro factor gives
  245 degrees per second at −32768. The nominal range of ±250 degrees per
  second on the product page is not a conversion factor.
- At 64 Hz rows 1–16 carry raw optical counts under `optical_channels`.
  The file preserves neither the active wavelength mapping nor the
  [packet width](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/muse/muse_athena.cpp#L38-L58)
  of 4, 8 or 16 counts. No PPG or haemoglobin measurement is inferred.
  Row 17 carries battery charge in percent.

Check the acquisition log before using a row marked
`auxiliary_width_unknown` or `optical_width_unknown`. A zero in that
position can be padding. These warnings apply only to the affected rows.

**Galea auxiliary file.** Supply preset 1 alongside preset 0. The
[BrainFlow 5.24.0 driver](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/openbci/galea.cpp#L470-L537)
writes two different quantities under the same EDA key (checked 2026-12-26).
At 50 Hz the auxiliary stream carries row 1 as `electrodermal.voltage` in
volts, rows 3 and 4 as red and infrared optical counts in that order, and
row 19 as the event marker. Read the voltage from `eda_voltage_channels`.
It never enters `eda_channels`, which expects conductance in microsiemens.
The driver computes conductance in row 2 without naming its output unit.
The adapter lists that row, temperature, battery and motion in
`refused_rows` until their units are verified.

Ganglion WiFi uses
[an experimental acceleration factor](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/openbci/inc/ganglion_wifi.h#L12)
in BrainFlow (checked 2026-12-26).

**WiFi shield recordings** (sources checked 2026-12-26)

The offline adapter reads the default presets of Cyton WiFi (5), Cyton
Daisy WiFi (6) and NTL WiFi (50). These boards have no live connection
or catalogue entry. Each shared electrical input appears once, as EEG
unless a montage assigns it to ECG, EMG or EOG. Analog channels hold
uncalibrated counts and appear in `refused`.

- [Cyton WiFi](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/openbci/cyton_wifi.cpp#L106-L138)
  and [Daisy WiFi](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/openbci/cyton_daisy_wifi.cpp#L112-L194)
  apply each channel's gain and store microvolts. The adapter preserves
  both banks of eight Daisy inputs. Acceleration uses the
  [OpenBCI scale](https://docs.openbci.com/Cyton/CytonDataFormat/) in g.
  Frames carry `accel_freshness_unverified` because values can persist
  between motion updates.
- [NTL WiFi](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/ntl/inc/ntl_wifi.h#L7-L13)
  uses a fixed 4.5 V reference and gain of 24 in its microvolt conversion.
  Frames carry `gain_assumed`. Check the settings in the acquisition log.
  The [driver](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/ntl/ntl_wifi.cpp#L87-L130)
  uses byte 28 for both motion and battery. Neither has a verified unit
  here, so the adapter excludes both.

**BrainAlive** (checked 2026-12-26). The [handshake](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainalive/brainalive.cpp#L25-L31)
supplies two gains and a reference voltage. The [EEG conversion](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainalive/brainalive.cpp#L405-L427)
multiplies the reference by 1000 without specifying its input unit.
The adapter declines this preset until the reference unit is documented.

**Neurosity headset identification** (sources checked 2026-12-26)

The [OSC raw feed](https://docs.neurosity.co/docs/api/osc/) uses 250 Hz for
Notion 1 and 2 and 256 Hz for Crown. All three BrainFlow descriptors assign
EEG to rows 1–8. For a known model, `fixed_montage_sites` maps these rows
in the [order recorded by BrainFlow](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L327-L347).

| Model | Electrode sites in row order |
| --- | --- |
| Notion 1 (13) | CP6, F6, C4, CP4, CP3, F5, C3, CP5 |
| Notion 2 (14) | CP5, F5, C3, CP3, CP6, F6, C4, CP4 |

The OSC guide describes amplitude values without specifying a unit for
either Notion model. Both remain unavailable for streaming and playback.

For Crown, check that only the intended headset is broadcasting. The
[BrainFlow receiver](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/neurosity/notion_osc.cpp#L195-L219)
ignores serial ports and Bluetooth addresses, so the live adapter rejects
both selectors. It requires the [Crown descriptor](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L463-L473).
A matching layout cannot identify a sender. Both live and recorded frames
carry `osc_sender_unverified`. Check the recording log before using a file.

**BioListener recording checks** (sources checked 2026-12-26)

Both files have 13 rows. The adapter refuses to open one file as two
presets, even through different links. Separate copies can still contain
the same data. Confirm the preset in the acquisition log before
analysis. The adapter checks the descriptor, but the files cannot prove
which preset produced them. Each frame carries `recording_provenance_unverified`.

- The default preset (500 Hz) stores eight shared electrical channels once.
  BrainFlow labels them EEG by default. Its
  [driver](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/biolistener/biolistener.cpp#L335-L360)
  already applies the channel gain and converts both ADC types to microvolts.
  Check that the gain used for conversion matches the hardware setting.
- Use the auxiliary preset (50 Hz) only for recordings with the
  [motion sensor enabled](https://github.com/serhii-matsyshyn/biolistener_firmware/blob/564c534d69f7e49e0b172bb5e5d0800ebca54ca9/platformio.ini).
  The [firmware](https://github.com/serhii-matsyshyn/biolistener_firmware/blob/564c534d69f7e49e0b172bb5e5d0800ebca54ca9/src/main.cpp#L188-L215)
  sends the [MPU6050 readings](https://github.com/adafruit/Adafruit_MPU6050/blob/2.2.6/Adafruit_MPU6050.cpp#L727-L751)
  in m/s², rad/s and °C. Temperature belongs to the sensor. The battery row
  holds volts. Frames mark the [initial 999](https://github.com/serhii-matsyshyn/biolistener_firmware/blob/564c534d69f7e49e0b172bb5e5d0800ebca54ca9/src/main.cpp#L30)
  as `not_reported`. BrainFlow [copies these values](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/biolistener/biolistener.cpp#L387-L395)
  without scaling them.

**AAVAA V3** (sources checked 2026-12-26)

[BrainFlow assumes a gain of 12](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/aavaa/inc/aavaa_v3.h#L39-L41)
when converting the eight shared inputs to microvolts. We have no
manufacturer confirmation for that value. Every frame carries
`gain_assumed`. Check the acquisition settings before interpreting amplitudes.
The [driver](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/aavaa/aavaa_v3.cpp#L541-L576)
uses host receipt time in row 15. It divides rotation values by 100 and
copies a battery byte without specifying units. The adapter reports
rows 9–12 in `refused_rows` with reason `unit_not_cited`.
The labels L1 through R4 describe input order without assigning scalp sites.

For ID 61, the [Python enumeration uses Pento](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/python_package/brainflow/board_shim.py#L78)
while the descriptor uses Sync-Neo (checked 2026-12-26). Match files by ID.

### Replaying Synchroni and OB recordings

Use the board ID from the recording session. IDs 59, 60 and 61 all have
eleven rows. Only ID 59 has a separate ECG input. The file width alone
cannot identify the model. For example, to read a Sync-Trio file locally,

```python
from pathlib import Path
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter, BrainFlowPlayback

reader = BrainFlowAdapter(
    DEVICE_CATALOG[DeviceType.SYNCHRONI_TRIO],
    playback=BrainFlowPlayback({0: Path("trio.tsv")}),
)
```

Pass the reader a default preset file written by BrainFlow. Call
`connect()` and `start_stream(callback)`, then `disconnect()` when done.
Frames are simulated. [OYMotion states the EEG and ECG units in microvolts](https://github.com/oymotion/SynchroniSDKPython/blob/dbecf48ab17afd33e8e216e92592fc758f393925/README.md#L277-L299).
The [driver copies those samples in arrival order](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/synchroni/src/synchroni_wrapper.cpp#L510-L563)
and uses the EEG time for the entire column. Both sources were checked on
2026-12-26. Every frame carries `sample_loss_unreported` because the file
omits individual loss flags. On IDs 58, 59 and 63 the ECG channel also
carries `ecg_alignment_unverified`. Avoid drawing timing conclusions
between EEG and ECG from these files.

### Assigning shared ExG rows

Local BrainFlow connections accept an optional `brainflow_exg_montage` on
`POST /api/v1/devices/connect` and the `connect` action on `/ws/devices`.
An entry such as `{"preset": 0, "row": 1, "modality": "ecg"}` selects ECG for
physical data row 1 of the default preset on a board that advertises that row under
both EEG and ECG. Use `eeg`, `emg`, `ecg` or `eog` from the attached board's
descriptor. Presets 0, 1 and 2 are default, auxiliary and ancillary.

Each row must have an audited or supported ExG sample unit and be shared by at least
two ExG modalities. The assignment changes its channel descriptor while preserving its
sample values, unit, timestamp and row order. Unassigned rows follow the board's
default precedence. The assignment lasts for this connection. Reconnecting without
an assignment restores the default.

The discovered device remains scoped to the authenticated account. The connection
requires `PUR-DEVICE` and an active `PUR-BIOMETRIC` grant before hardware is opened.
Biometric withdrawal closes affected connections and forgets cached samples. Invalid,
duplicate or unsupported assignments are refused before the transport is opened.
The Devices page offers the same optional assignments during local BrainFlow connection.

### Replaying a recording

Use `DeviceOrchestrator.list_brainflow_recordings()` to inspect all 63
hardware IDs in the pinned SDK. Each entry reports the board ID, display
name, catalogue type if available, usable preset numbers and a reason
when no preset is available. The lookup opens no transport. It describes
local file support without granting permission to process a recording.

Pass the board ID from the acquisition log to `connect_recording`.
This in-process method covers both catalogue entries and the eight
recording-only IDs. For example, given your configured `manager` and
authenticated `owner`, open a Galea recording as follows.

```python
from pathlib import Path

from fluctara.devices.neuro.brainflow_adapter import BrainFlowPlayback

files = BrainFlowPlayback({0: Path("galea.tsv")})
receipt = manager.connect_recording(3, files, owner=owner)
try:
    print(manager.status(owner=owner)["connections"][receipt["device_id"]])
finally:
    manager.disconnect(receipt["device_id"], owner=owner)
```

The manager needs a biometric consent checker. It checks the account
before opening files, before starting playback and on each frame.
Withdrawal through the service stops the session and clears cached samples.
A standalone manager should call `forget_biometrics(owner)` on withdrawal.
A recording connection rejects external frames through `ingest_frame`.
The hosted service refuses local playback. No HTTP or WebSocket request
accepts a file path.

- **What it does.** `BrainFlowPlayback` replays a catalogue or recording-only model through BrainFlow's playback board, with the recorded board as `master_board`.
  - It maps each preset (0 default, 1 auxiliary, 2 ancillary) to a file `DataFilter.write_file` wrote; preset 0 is required.
  - Use integer preset IDs. Both connection methods reject the entire recording before
    opening files if any supplied preset lacks an audited layout for the model.
  - `DeviceOrchestrator.connect(..., brainflow_playback=...)` uses it in-process; no route exposes it.
- **Recorded events and time.** Keep each file unchanged until replay ends.
  By default BrainFlow [replaces timestamps](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/playback_file_board.cpp#L354-L360)
  and [writes zero when its event queue is empty](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/board.cpp#L170-L179)
  (checked 2026-12-26). The adapter requests `old_timestamps` and reads each
  preset file alongside the native player. It compares every field except
  the marker before restoring the file's events to capture blocks and frames.
  A mismatch ends the stream with `transport_error` before the affected
  block reaches either consumer. BrainFlow can [skip a row with the wrong number of fields](https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/playback_file_board.cpp#L276-L325)
  and keep polling at the end of the file (checked 2026-12-26).
  When a poll returns no samples, the adapter checks the next row once per
  preset. It keeps a valid row until its sample arrives. A malformed row
  or a line longer than 8,191 bytes including the line ending triggers
  `transport_error`, even on the last row. A pause or a clean end of file
  is normal. The check cannot identify whole rows missing from the file.
- **Guards.** Hosted production refuses playback. Both `connect_recording`
  and `connect(..., brainflow_playback=...)` require an owner and a consent
  checker. They check the owner's `PUR-BIOMETRIC` grant before opening files,
  before starting the stream and on each frame.
- **Always simulated.** Every frame of a replay carries `source.simulated: true`, a synthetic-simulation clock and the source kind `brainflow.playback.*`. The receipt reports `qualification: simulated_unqualified`. Connection status reports `simulated: true`. The closed loop's trust receipts keep each frame's `source_kind` and `source_simulated`, so a replay is never recorded as live device data.
- **Never commanded.** The closed loop admits and projects a replay's frames, but they never reach its adaptation rules.
  - Each admitted replay frame names `replay_not_commandable` in its outcome and increments the
    `replay_command_refusals` counter in `status()`, including during idle preview. The counter describes admitted
    frames that cannot command the loop. Starting a session resets it.
  - Offline shadow qualification of a replayed EDF recording (`replay.edf`) still commands its own coordinator, because the rule reads the source kind.

## Standalone device compatibility routes

**Modules:** `src/fluctara/api/v1/focuscalmcompat.py`, `src/fluctara/api/v1/apollocompat.py`, `src/fluctara/api/v1/devicescompat.py`

These routes keep the paths and request shapes of the standalone client. None of them reaches hardware and none stores anything; real connections use `/api/v1/devices` and `/ws/devices`. Earlier versions returned fixed scan results with made-up Bluetooth addresses and serial ports, created "connected" devices for any id or name, and served focus, calm, EEG, PPG, heart-rate and HRV values computed from sines of the clock, a random calibration noise floor and fixed library versions.

| Prefix | What works | What is refused or empty |
|--------|------------|--------------------------|
| `/api/v1/focuscalm` | `POST /scan` answers `available: false`, no devices, and the catalogue requirement (no published protocol, no BrainFlow board). | `connect`, `calibrate` and `session/start` answer 501 (`provider: focuscalm`). `session/stop`, `metrics` and `device/{id}` answer 404; `disconnect` removes nothing. |
| `/api/v1/apollo` | `POST /scan` answers no devices with the catalogue requirement. `GET /vibes` lists the fixed vibe entries; `GET /recommend` looks up a fixed table by state and time of day and says in `basis` that `hrv` and `stress` are not used; an `hrv` value travels only in the body of `POST /recommend` (in the query string it is refused with 400, since 2026-11-21, so proxies and access logs never keep it) and, as a reading the request carries, needs the explicit `PUR-BIOMETRIC` choice (403 `privacy_choice_required` without it, since 2026-11-19). | `connect` and `vibe/start` (after the vibe name is validated) answer 501 (`provider: apollo_neuro`). `vibe/stop`, `intensity` and `session/{id}` answer 404; `disconnect` removes nothing. |
| `/api/v1/devices` (compat) | `POST /scan` answers no devices with the requirement; the list, `dashboard`, `health` and `data/aggregated` report no devices and no values. | `POST /{device_id}/connect` answers 501 (`provider: hardware_bridge`); every other per-device route answers 404. |
| `/api/v3/devices` | `GET /available` names the EEG devices `/api/v1/devices` can connect in this server process; `GET /eeg/supported` lists the catalogue's EEG devices with `integration` and `server_connectable`, giving channels and sample rate only where an adapter reads them; `GET /libraries/status` reports whether BrainFlow and bleak are installed and their versions; `GET /status` reports `available: false`. | `eeg/connect`, `ble/connect`, `data/current`, `data/eeg`, `data/hrv`, `data/heart-rate`, `calibrate` and `serial-ports` answer 501. Disconnects and stream control report zero devices; a named device is 404. |

## WebSocket `/ws/devices`

**Module:** `src/fluctara/ws/devices.py`

Full-duplex WebSocket for device control and real-time EEG/HR data streaming. Once a device is connected, the server pushes `eeg_data` frames continuously until the device is disconnected.

### Connection

``` text
ws://host:port/ws/devices
```

### Actions

| Action       | Parameters                                                                                          | Server Response                                                                                                                                |
|--------------|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| `connect`    | `device_type` (required); synthetic: `eeg_frequency_hz` or `hr_bpm`; physical: `discovery_device_id`, `allow_unqualified_device`, `serial_port`, `mac_address` | `{"type": "connected", "device_id": "...", "qualification": "...", ...}`, or `{"type": "error", "code": "privacy_choice_required", "purpose": "PUR-DEVICE", "reason": "<reason>"}` (carrying the `ProcessingGate` denial code: `missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`) when a physical device lacks `PUR-DEVICE`, or `{"type": "error", "msg": "..."}` for the same refusals as REST. Withdrawing `PUR-DEVICE` disconnects physical devices on this socket manager as well as REST. After connection, the server pushes `{"type": "eeg_data", ...}` frames. |
| `disconnect` | `device_id`                                                                                         | `{"type": "disconnected", "device_id": "..."}`. Stops data streaming for the device.                                                           |
| `status`     | ---                                                                                                 | `{"type": "status", ...}` with all active connections.                                                                                         |
| `ingest_frame` | `frame` (`fluctara.frame.v1` `SignalFrame`)                                                       | `{"type": "frame_ingested", ...}`. Every client `ingest_frame` payload targets the account's own closed-loop coordinator and requires `PUR-BIOMETRIC` regardless of `frame.source.simulated`, otherwise answering `{"type": "error", "code": "privacy_choice_required", "purpose": "PUR-BIOMETRIC", "reason": "<reason>"}` with the `ProcessingGate` denial code (`missing_grant`, `withdrawn`, `expired`, `restricted`, or `objected`) without updating the coordinator (matching `/ws/closedloop`). |

### Data Stream

After a successful `connect`, the server pushes data frames at the device's native sample rate. New clients consume the canonical `frame`; legacy fields remain a compatibility projection:

``` text
{
  "type": "eeg_data",
  "frame": {"schema": "fluctara.frame.v1", "frame_type": "signal", "...": "..."},
  "eeg_channels": [[0.12, -0.34]],
  "sample_rate": 256.0,
  "timestamp": 1711234567.89
}
```

Each socket has a queue for up to 100 samples from its account. Samples
from other accounts cannot displace them. Before sending each sample,
the socket checks that the account still owns the connection. Disconnecting
the socket removes the listener and cancels its drain task.

In Python, use `manager.add_listener(queue, owner=user_id)` for account
data. Omitting `owner` subscribes a trusted local consumer to all accounts.
Use a fresh queue for each account. Call `manager.remove_listener(queue)`
to stop delivery. Removal waits for a write already in progress and cancels
pending writes to that subscription. Registering the same queue again starts
a new subscription. Samples already in the queue stay with the consumer.

A full queue drops its oldest sample to make room for the new one. The
manager calls `task_done()` on the item it discards. Consumers that track
work with `join()` must still call `task_done()` for each item they take.
Closing one queue with `shutdown()` leaves other subscriptions running.
The manager counts each failed delivery in `listener_drops`.

## Source Files

| Component                  | Location                                 |
|----------------------------|------------------------------------------|
| Device REST routes         | `src/fluctara/api/v1/devices.py`         |
| Hardware v2 REST routes    | `src/fluctara/api/v1/hardwarev2.py`      |
| Wearable compatibility routes | `src/fluctara/api/v1/wearablescompat/` |
| Wearable compatibility service | `src/fluctara/devices/wearables_compat.py` |
| Wearable provider bridges | `src/fluctara/devices/wearables_compat_bridges/` |
| Provider refusal (HTTP 501) | `src/fluctara/devices/provider_integration.py` |
| Standalone device compatibility routes | `src/fluctara/api/v1/focuscalmcompat.py`, `apollocompat.py`, `devicescompat.py` |
| Simulated EEG sessions | `src/fluctara/api/v1/eeg.py`, `eeg_compat.py` |
| Glucose (CGM) routes | `src/fluctara/api/v1/cgmreports.py`, `cgmcompat.py`, `cgmreportcompat.py`, `src/fluctara/devices/metabolic/cgm_reports.py` |
| Device WebSocket           | `src/fluctara/ws/devices.py`             |
| Device orchestrator        | `src/fluctara/devices/orchestrator.py`   |
| Device catalogue             | `src/fluctara/devices/catalog.py`        |
| Wearable provider surface  | `src/fluctara/hardwarev2/wearables.py`   |
| Hardware v3 compatibility routes | `src/fluctara/api/v1/hardwarev2compat.py` |
| Hardware v2 ORM engine     | `src/fluctara/hardwarev2/orm_devices.py` |

## Browser Web Bluetooth Drivers (Chromium Desktop & Android)

- **Polar H10 (`web_bluetooth`, `adapter_implemented_unqualified`):** Polar PMD (`FB005C80-02E7-F387-1CAD-8ACD2D8DF0C8`) with control-point acknowledgement (`0xF0` responses), 130 Hz single-lead ECG (signed 24-bit µV), 25/50/100/200 Hz 3-axis accelerometer (uncompressed `0x00`/`0x01`/`0x02` and delta-compressed `0x80`/`0x81`/`0x82` with 16-bit/24-bit reference samples and scale factor), and online Pan-Tompkins RR extraction tagged with host-receive timing (`host_receive`/`host_observed`; hardware timing qualification remains open). Polar Verity Sense supports 55/135 Hz four-channel optical PPG, quality-gated optical PPI and 52 Hz acceleration over Web Bluetooth. It lacks ECG.
- **Muse 2 & Muse S (`web_bluetooth`, `adapter_implemented_unqualified`):** Interaxon GATT (`0xFE8D`, presets `p21`/`p50`) 256 Hz 12-bit packed EEG (µV), 64 Hz 24-bit packed PPG, 52 Hz 6-axis IMU, packet-loss quality annotations, and signal-derived electrode contact quality.
- **Browser coverage:** Web Bluetooth is supported in Chromium desktop and Android browsers only; Safari, iOS WebKit, and Firefox display an explicit capability notice pointing to the native host.
