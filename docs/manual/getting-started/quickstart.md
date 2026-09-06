# Quickstart

This guide walks through the core operations in under 5 minutes. It assumes you have completed the [Installation](installation.md).

## Start the Server

``` bash
fluctara serve
```

The API starts on `http://localhost:8000`. All endpoints are available immediately. No database configuration is required — engines operate in-memory by default.

## Generate a Binaural Beat

``` bash
# Via CLI (direct WAV file output)
fluctara generate -o focus.wav --carrier 400 --beat 10 --duration 60

# Via API
curl -X POST http://localhost:8000/api/v1/audio/binaural \
  -H "Content-Type: application/json" \
  -d '{"carrier_hz": 400, "beat_hz": 10, "duration_s": 60}'
```

This produces a 60-second stereo WAV file with a 10 Hz alpha-band binaural beat (left ear 400 Hz, right ear 410 Hz).

## Check Brainwave Bands

``` bash
curl http://localhost:8000/api/v1/entrainment/bands
```

Returns the canonical brainwave band definitions:

``` json
{
  "delta": {"min_hz": 0.5, "max_hz": 4.0},
  "theta": {"min_hz": 4.0, "max_hz": 8.0},
  "alpha": {"min_hz": 8.0, "max_hz": 13.0},
  "beta": {"min_hz": 13.0, "max_hz": 30.0},
  "gamma": {"min_hz": 30.0, "max_hz": 100.0}
}
```

## Start an Entrainment Session

``` bash
curl -X POST http://localhost:8000/api/v1/entrainment/start \
  -H "Content-Type: application/json" \
  -d '{"target_hz": 10.0, "duration_s": 300}'
```

This starts a 5-minute alpha entrainment session. Use the session ID from the response to query snapshots:

``` bash
curl http://localhost:8000/api/v1/entrainment/snapshot/{session_id}
```

## Explore SCPN State

``` bash
# Initialise the 16-layer SCPN system
curl -X POST http://localhost:8000/api/v1/scpn/init

# Step the UPDE integrator forward
curl -X POST http://localhost:8000/api/v1/scpn/step

# Read the current phase state and coherence
curl http://localhost:8000/api/v1/scpn/state
```

The state response includes the 16-element phase vector and the Kuramoto order parameter $R$ (global coherence).

## List Available Protocols

``` bash
curl http://localhost:8000/api/v1/protocols/info/gamma
```

Returns protocol details including session duration, target frequency, carrier configuration, and literature references.

## Run Baseline Calibration

For EEG-equipped setups, calibrate the system before a scored session:

``` bash
fluctara calibrate --duration 10 --sample-rate 256
```

This records a 10-second baseline at 256 Hz, establishing per-band power baselines for EVS scoring.

## Next Steps

- [Your First Scored Session](first-session.md) — complete walkthrough of a scored session
- [Tutorial: Binaural Beat Session](../tutorials/binaural-session.md) — detailed binaural beat tutorial
- [Tutorial: Closed-Loop Feedback](../tutorials/closed-loop.md) — real-time closed-loop feedback
- [CLI Reference](../userguide/cli.md) — full CLI reference
- [Device Integration](../userguide/devices.md) — connect EEG and HRV sensors
