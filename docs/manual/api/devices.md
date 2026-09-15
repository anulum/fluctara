# Devices & Hardware Integration

This page documents both the core device-management API (`/api/v1/devices`) and the Hardware Integration v2 API (`/api/v1/hardwarev2`), which adds OAuth-based wearable provider connections, platform-specific features, and standalone recording sessions.

## `/api/v1/devices` — Device Management

**Module:** `src/fluctara/api/v1/devices.py` **Prefix:** `/api/v1/devices`

Manages the lifecycle of biometric input devices (EEG headsets, HR monitors, fNIRS sensors, synthetic test sources). The `DeviceOrchestrator` singleton maintains active connections and streams data to consumers.

The catalogue selects adapter implementations only and is returned with `authority: catalogue_only`. It is not capability evidence. Physical REST and WebSocket connections require an owner-scoped descriptor recorded through the [Capability Discovery](capabilities.md) API. Synthetic devices remain explicitly `simulated_unqualified`.

### Integration status

Every catalogue entry lists `paths`: each way its data could reach FLUCTARA (`synthetic`, `brainflow_local`, `web_bluetooth`, `web_serial`, `emotiv_cortex_local`, `cloud_oauth`, `vendor_sdk`, `companion_app` or `none`) with a `status` and a plain `requirement`. The entry's `integration` is its strongest path status:

- `simulated_unqualified` — a generated source for testing, never a physical signal.
- `adapter_implemented_unqualified` — code exists that can reach the device; no physical test has qualified it.
- `operator_access_required` — a client exists, but the operator must register an application, account or agreement.
- `not_integrated` — nothing can reach the device yet; the requirement says what is missing.

No device is `hardware_qualified`; that needs a record in the [Qualification](qualification.md) registry. `server_connectable` is true only for a `brainflow_local` adapter that this server process can run, which means a local installation with the device attached: OpenBCI Cyton (USB dongle, serial port), Muse 2 and Muse S (BrainFlow's native Bluetooth boards) and Neurosity Crown (on the same network). Every other physical type is refused with 409 and its requirements before any descriptor or consent check, and no physical type ever falls back to BrainFlow's synthetic board. A successful physical connection reports `qualification: adapter_implemented_unqualified`.

Replay, BrainFlow and LSL adapters emit canonical `fluctara.frame.v1` signal frames. The orchestrator's compatibility projection retains that record under `frame` while exposing the older channel-major fields. Adapter replay certification is documented in [Adapter Replay Conformance](device_conformance.md); it is not physical device qualification.

Smartwatch acquisition and recovery constraints differ by platform and mode. The vendor-neutral edge-node contract, official-source matrix, bounded offline buffer and cursor replay are documented in [Smartwatch Edge Sync](edge_sync.md).

### Instrument-derived visual calibration

The authenticated `/api/v1/capabilities/visual-calibrations` collection retains immutable current revisions for display optical metrology. A submission binds its display fingerprint, exact capability revision, active qualification version, channel calibration identity, meter and meter-calibration reference, expiry, full-range luminance/CIE x-y transfer curve, refresh/VRR envelope, viewing geometry, ambient illuminance, and measurement uncertainty. The server accepts it only when the exact display exposes a current instrument-measured visual actuator and the active qualification names that actuator.

These profiles make calibrated browser execution possible; they do not qualify a display or make a photosensitivity or exposure-safety claim. A missing, expired, stale, non-instrumented, or tuple-mismatched profile must result in no flicker output. `POST` appends or exactly replays a revision, `GET` lists the authenticated owner's current profiles, and `GET /visual-calibrations/{profile_id}` remains owner scoped.

### REST Endpoints

| Method | Path          | Request Model       | Description                                                                                                                                                                                                                 |
|--------|---------------|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/catalog`    | ---                 | List every catalogue device type with `category`, `board_id`, `eeg_channels`, `sample_rate`, `display_name`, `integration`, `server_connectable` and `paths`. Returns `{"authority": "catalogue_only", "negotiation_required_for_physical": true, "devices": [...]}`. |
| POST   | `/connect`    | `ConnectRequest`    | Connect a synthetic source (`eeg_frequency_hz` or `hr_bpm`) or a server-connectable physical device. A physical device needs `discovery_device_id` of a present or degraded descriptor with the same `catalogue_type`, a `PUR-DEVICE` grant, and `allow_unqualified_device` for an unrecognised device; optional `serial_port` and `mac_address` reach the adapter. 409 for a device without an adapter or without a usable descriptor, 404 for an unknown descriptor, 400 when the adapter cannot open the device. |
| POST   | `/disconnect` | `DisconnectRequest` | Disconnect a device by `device_id`. Returns `{"status": "disconnected"}`. 404 if the device is not found.                                                                                                                   |
| GET    | `/status`     | ---                 | Summary of all active connections: device IDs, types, connection timestamps, and streaming state.                                                                                                                           |
| GET    | `/data`       | ---                 | Return the latest data frame from all connected devices. Fields include canonical `frame` plus compatibility `eeg_channels`, `sample_rate`, `hr_rr_ms`, and `timestamp` values. Returns nulls when no device is streaming.  |

### Request Models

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

## `/api/v1/hardwarev2` — Hardware Integration v2

**Module:** `src/fluctara/api/v1/hardwarev2.py` **Prefix:** `/api/v1/hardwarev2`

Extends device management with OAuth-based wearable provider connections (Oura, WHOOP, Garmin, Polar, Apple Health), platform-specific features (Apple Watch complications), and standalone recording sessions for devices that operate without the full orchestrator.

### REST Endpoints

| Method | Path                               | Request Model              | Description                                                                                                                                                                               |
|--------|------------------------------------|----------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| GET    | `/providers`                       | ---                        | List available hardware providers (Oura, WHOOP, Garmin, Polar, Apple Health, etc.) with their OAuth status and capabilities.                                                              |
| POST   | `/providers/{provider}/connect`    | `ConnectRequest`           | Connect to a wearable provider using OAuth credentials. Requires `access_token`; `refresh_token` and `user_id` are optional. Returns connection details including sync status.            |
| POST   | `/providers/{provider}/disconnect` | Query params               | Disconnect a provider for the given `user_id` (default `"default"`). Returns `{"disconnected": true}`. 404 if no active connection exists.                                                |
| GET    | `/status/{provider}`               | Query params               | Check connection status for a specific provider and `user_id`. Returns sync timestamps, data freshness, and error state.                                                                  |
| GET    | `/oura/readiness`                  | Query params               | Fetch the latest Oura readiness score for the given `user_id`. Requires an active Oura connection. 403 if not connected.                                                                  |
| GET    | `/whoop/recovery`                  | Query params               | Fetch the latest WHOOP recovery score for the given `user_id`. Requires an active WHOOP connection. 403 if not connected.                                                                 |
| POST   | `/apple-watch/complication`        | `ComplicationRequest`      | Configure an Apple Watch complication. Specify `complication_type` (e.g. `"hrv_gauge"`) and `data_source` (e.g. `"oura"`). Requires an active Apple Health connection.                    |
| POST   | `/standalone-session`              | `StandaloneSessionRequest` | Start a standalone biometric recording session outside the orchestrator. Provide `device_type` (e.g. `"polar_h10"`) and optional `config` dict. Returns session metadata with session ID. |
| GET    | `/standalone-session/{session_id}` | ---                        | Retrieve the status and data of a standalone session. 404 if the session does not exist.                                                                                                  |

### Request Models

**ConnectRequest (hardwarev2):**

``` json
{
  "user_id": "user_42",
  "access_token": "oauth_access_token_here",
  "refresh_token": "oauth_refresh_token_here"
}
```

**ComplicationRequest:**

``` json
{
  "user_id": "user_42",
  "complication_type": "hrv_gauge",
  "data_source": "oura"
}
```

**StandaloneSessionRequest:**

``` json
{
  "user_id": "user_42",
  "device_type": "polar_h10",
  "config": {"sample_rate_hz": 130}
}
```

## `/api/v2` — Wearable compatibility routes

**Module:** `src/fluctara/api/v1/wearablescompat.py` **Service:** `src/fluctara/devices/wearables_compat.py`

These routes keep the request shapes of the standalone wearable bridge. Every route needs an authenticated account except `GET /api/v2/terra/providers` and the signed `POST /api/v2/terra/webhook`. No vendor account is reached from them: the server holds no provider OAuth client, token exchange or partner agreement for Garmin, WHOOP, Huawei, Terra or Dexcom.

| Prefix | What works | What is refused |
|--------|------------|-----------------|
| `/api/v2/apple-watch` | Watches and HealthKit samples reported by a companion app; sessions and summaries computed from those samples. `POST /connect-simulated` adds a watch marked `simulated: true`. | --- |
| `/api/v2/wearables` (Garmin, WHOOP) | `POST /connect-simulated`; stress, recovery, sleep, activity, strain and readiness then return generated values, each entry and summary marked `simulated: true`. | `GET /auth-url` and `POST /auth/callback` answer 501; no token is created. An unknown provider is 400. |
| `/api/v2/huawei` | `POST /connect-simulated`; the data routes then return generated values marked `simulated: true`. | `GET /auth-url` and `POST /auth/callback` answer 501. |
| `/api/v2/terra` | `POST /connect/simulated` creates a simulated Terra user owned by the caller; its data routes return generated values marked `simulated: true`. Signed webhooks are verified and retained; an `auth` event adds or replaces the Terra user, `deauth` and `access_revoked` remove it, and other events only record their time. `GET /status` reports `simulated_only`. | `POST /connect/widget` answers 501 and returns no widget URL. Data routes for a user added by a real webhook answer 501, because nothing can read that user's data. |
| `/api/v2/emotibit` | A simulated EmotiBit only (`POST /connect/simulated`); snapshots and signal views are generated. | --- |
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
| `connect`    | `device_type` (required); synthetic: `eeg_frequency_hz` or `hr_bpm`; physical: `discovery_device_id`, `allow_unqualified_device`, `serial_port`, `mac_address` | `{"type": "connected", "device_id": "...", "qualification": "...", ...}`, or `{"type": "error", "msg": "..."}` for the same refusals as REST. After connection, the server pushes `{"type": "eeg_data", ...}` frames. |
| `disconnect` | `device_id`                                                                                         | `{"type": "disconnected", "device_id": "..."}`. Stops data streaming for the device.                                                           |
| `status`     | ---                                                                                                 | `{"type": "status", ...}` with all active connections.                                                                                         |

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

The stream is managed by an internal listener queue (capacity 100). Disconnecting the WebSocket automatically removes the listener and cancels the drain task.

## Source Files

| Component                  | Location                                 |
|----------------------------|------------------------------------------|
| Device REST routes         | `src/fluctara/api/v1/devices.py`         |
| Hardware v2 REST routes    | `src/fluctara/api/v1/hardwarev2.py`      |
| Wearable compatibility routes | `src/fluctara/api/v1/wearablescompat.py` |
| Wearable compatibility service | `src/fluctara/devices/wearables_compat.py` |
| Provider refusal (HTTP 501) | `src/fluctara/devices/provider_integration.py` |
| Device WebSocket           | `src/fluctara/ws/devices.py`             |
| Device orchestrator        | `src/fluctara/devices/orchestrator.py`   |
| Device catalog             | `src/fluctara/devices/catalog.py`        |
| Wearable integration suite | `src/fluctara/hardwarev2/wearables.py`   |
| Hardware v2 ORM engine     | `src/fluctara/hardwarev2/orm_devices.py` |
