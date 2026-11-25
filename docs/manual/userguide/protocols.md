# Protocol Reference

This page provides a practical reference for all entrainment protocols. For the underlying science, see [Clinical Protocols](../theory/clinical-protocols.md).

## Protocol Overview

| Protocol    | Target Hz  | Duration | Device needed | Primary use                                 |
|-------------|------------|----------|---------------|---------------------------------------------|
| Gamma       | 40         | 60 min   | Optional      | Cognitive enhancement, Alzheimer's research |
| Vagus       | 20         | 30 min   | Optional      | Stress reduction, vagal tone                |
| HRV         | 0.1        | 20 min   | HR sensor     | Heart rate coherence training               |
| Tinnitus    | Variable   | 30 min   | Optional      | Tinnitus symptom management                 |
| ANS         | Variable   | 20 min   | HR sensor     | Autonomic nervous system balance            |
| Breath      | 0.1        | 15 min   | Optional      | Guided resonance breathing                  |
| Chronotype  | Variable   | Variable | None          | Session timing optimisation                 |
| IAF         | Individual | 10 min   | EEG           | Individual alpha frequency calibration      |
| Cross-modal | Variable   | Variable | Multi-device  | Audio + visual + haptic entrainment         |

## Starting a Protocol

All protocols follow the same API pattern:

``` bash
# Start with defaults
curl -X POST http://localhost:8000/api/v1/protocols/{protocol}/start

# Start with custom duration
curl -X POST http://localhost:8000/api/v1/protocols/{protocol}/start \
  -H "Content-Type: application/json" \
  -d '{"duration_min": 30}'
```

Replace `{protocol}` with: `gamma`, `vagus`, `hrv`, `tinnitus`, `ans`, `breath`.

## Managing Sessions

``` bash
# List active sessions
curl http://localhost:8000/api/v1/protocols/sessions

# Get session details
curl http://localhost:8000/api/v1/protocols/session/{session_id}

# End a session early
curl -X POST http://localhost:8000/api/v1/protocols/session/{session_id}/end
```

## Protocol-Specific Configuration

**Tinnitus (requires tinnitus frequency):**

``` bash
curl -X POST http://localhost:8000/api/v1/protocols/tinnitus/start \
  -d '{
    "method": "notched_music",
    "tinnitus_hz": 6000,
    "notch_width_hz": 500
  }'
```

Methods: `notched_music`, `residual_inhibition`, `masking`. `neuromodulation` is refused with 422 and its reason: no cited protocol for sound aimed at the tinnitus pitch has been approved (since 2026-11-25).

**ANS (requires mode selection):**

``` bash
curl -X POST http://localhost:8000/api/v1/protocols/ans/start \
  -d '{"mode": "parasympathetic"}'
```

Modes: `parasympathetic`, `sympathetic`, `balanced`, `vagal_tone`, `stress_recovery`.

**Breath pacer (custom breathing rate):**

``` bash
curl -X POST http://localhost:8000/api/v1/protocols/breath/start \
  -d '{
    "breaths_per_minute": 6.0,
    "inhale_ratio": 0.4,
    "exhale_ratio": 0.6
  }'
```

**IAF calibration (requires EEG):**

``` bash
curl -X POST http://localhost:8000/api/v1/protocols/iaf/calibrate \
  -d '{"duration_s": 60, "eyes": "closed"}'
```

Returns the detected peak alpha frequency for the individual user.

## Session Design Guide

**Morning focus protocol:**

1.  Breath pacer (5 min, 6 bpm) — parasympathetic activation
2.  Alpha entrainment (10 min, IAF) — calm alertness
3.  Beta entrainment (15 min, 16 Hz) — active focus

**Evening wind-down:**

1.  Alpha entrainment (10 min) — transition from work
2.  Theta entrainment (10 min, 6 Hz) — deep relaxation
3.  Delta entrainment (10 min, 2 Hz) — sleep preparation

**Clinical session:**

1.  HRV coherence training (10 min) — establish baseline coherence
2.  Gamma protocol (60 min) — clinical stimulation
3.  Post-session PHQ-9 assessment

See [Tutorial: Clinical Protocol Session](../tutorials/clinical-protocol.md) for the full clinical workflow.
