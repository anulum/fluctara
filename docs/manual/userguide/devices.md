# Device Integration

Fluctara supports 30+ biometric devices across four categories: EEG (neuroimaging), heart rate / HRV (wearables), fNIRS, and metabolic (CGM). All devices are managed through the unified device API.

## Supported Devices

### EEG & Neuroimaging

| Device          | Channels | Sample Rate | Notes                           |
|-----------------|----------|-------------|---------------------------------|
| Muse 2          | 4        | 256 Hz      | Consumer EEG, BLE connection    |
| Muse S          | 4        | 256 Hz      | Sleep-optimised variant         |
| OpenBCI Cyton   | 8        | 250 Hz      | Research-grade, open-source     |
| Neurosity Crown | 8        | 256 Hz      | Developer-focused               |
| Emotiv EPOC X   | 14       | 256 Hz      | High channel count, research    |
| Emotiv Insight  | 5        | 128 Hz      | Compact form factor             |
| FocusCalm       | 2        | 512 Hz      | Consumer neurofeedback          |
| Mendi           | —        | 10 Hz       | Consumer fNIRS (frontal cortex) |

### Heart Rate & Wearables

| Device                   | Integration                      |
|--------------------------|----------------------------------|
| Polar H10 / Verity Sense | BLE direct, RR intervals for HRV |
| Oura Ring                | Cloud API, readiness scores      |
| WHOOP Band               | Cloud API, recovery metrics      |
| Apple Watch              | HealthKit sync, complications    |
| Fitbit                   | Cloud API                        |
| Garmin                   | Cloud API                        |
| Samsung Galaxy Watch     | Samsung Health API               |
| Huawei                   | Huawei Health API                |
| Withings                 | Cloud API                        |
| Eight Sleep              | Sleep tracking integration       |

### Biofeedback

| Device       | Integration                                      |
|--------------|--------------------------------------------------|
| EmotiBit     | Multimodal sensor fusion (EDA, PPG, temperature) |
| HeartMath    | Coherence biofeedback                            |
| Lief         | Wearable HRV patch                               |
| Spire        | Breathing resonance tracker                      |
| Apollo Neuro | Haptic vibrational therapy wearable              |

### Metabolic (CGM)

| Device          | Integration                   |
|-----------------|-------------------------------|
| Dexcom G6/G7    | Continuous glucose monitoring |
| FreeStyle Libre | Flash glucose monitoring      |

## Connecting a Device

**Step 1 — Browse the catalogue:**

``` bash
curl http://localhost:8000/api/v1/devices/catalog
```

**Step 2 — Connect:**

``` bash
curl -X POST http://localhost:8000/api/v1/devices/connect \
  -H "Content-Type: application/json" \
  -d '{
    "device_type": "muse_2",
    "params": {
      "channel_count": 4,
      "sample_rate": 256
    }
  }'
```

**Step 3 — Verify connection:**

``` bash
curl http://localhost:8000/api/v1/devices/status
```

**Step 4 — Start streaming:**

For real-time data, use the WebSocket endpoint:

``` python
import asyncio
import websockets
import json

async def stream_eeg():
    async with websockets.connect("ws://localhost:8000/ws/devices") as ws:
        await ws.send(json.dumps({
            "action": "connect",
            "device_type": "muse_2"
        }))

        while True:
            data = json.loads(await ws.recv())
            print(f"EEG: {data['channels']}")

asyncio.run(stream_eeg())
```

## Synthetic Device (Testing)

For development without hardware, the synthetic EEG adapter generates realistic band-distributed signals:

``` bash
curl -X POST http://localhost:8000/api/v1/devices/connect \
  -H "Content-Type: application/json" \
  -d '{"device_type": "synthetic_eeg", "params": {"sample_rate": 256}}'
```

The synthetic device produces signals with configurable:

- Band power distribution (delta through gamma)
- Noise level
- Artifact probability
- Sample rate

This enables full pipeline testing — EVS scoring, closed-loop adaptation, and session grading — without any physical hardware.

## Hardware v2 Integration

The v2 hardware API (`/api/v1/hardwarev2/`) lists Oura, WHOOP, Apple Watch, Garmin and Polar with what each would need. None of them is integrated: connecting, readiness, recovery, Apple Watch complications and standalone sessions answer 501 and name the missing application, agreement or app.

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

## Dependencies

- **BrainFlow** (`pip install brainflow`) — required for EEG devices (Muse, OpenBCI, Neurosity, Emotiv, FocusCalm)
- **Bleak** (`pip install bleak`) — required for BLE transport (Polar, Apollo Neuro)
- **httpx** (`pip install httpx`) — required for cloud API integrations (Oura, WHOOP, Fitbit, etc.)

Install all device dependencies:

``` bash
pip install -e ".[devices]"
```
