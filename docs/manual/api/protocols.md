# Clinical Protocols

**Module:** `src/fluctara/api/v1/protocols.py` **Prefix:** `/api/v1/protocols`

The protocols API generates clinically referenced audio stimulation and manages protocol sessions. It covers eight protocol types: gamma entrainment (40 Hz), vagus nerve stimulation (SSP-inspired), HRV biofeedback breathing guides, tinnitus therapy (notched music, residual inhibition), individual alpha frequency (IAF) personalisation, theta-gamma coupling, autonomic nervous system (ANS) protocol selection, and breath pacing.

Audio generation delegates to the NumPy-based `ClinicalProtocolGenerator`; session lifecycle management uses the ORM-backed `ORMProtocolSessionStore`.

For the underlying clinical evidence and protocol design rationale, see [Clinical Protocols](../theory/clinical-protocols.md).

## Endpoints

| Method | Path                          | Request Model         | Description                                                                                                                                                               |
|--------|-------------------------------|-----------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/gamma/generate`             | `GammaRequest`        | Generate a gamma-band (40 Hz) entrainment audio stimulus with configurable carrier frequency, modulation depth, and optional binaural beat component.                     |
| POST   | `/vagus/generate`             | `VagusRequest`        | Generate a vagus nerve stimulation audio using SSP-inspired filtering and configurable intensity.                                                                         |
| POST   | `/hrv/generate`               | `HRVRequest`          | Generate an HRV biofeedback breathing guide at the specified breathing rate (default 6.0 breaths/min for cardiac coherence).                                              |
| POST   | `/tinnitus/generate`          | `TinnitusRequest`     | Generate tinnitus therapy audio. Supports `notched_music`, `residual_inhibition`, and `neuromodulation` protocols with configurable tinnitus frequency and notch width.   |
| GET    | `/info/{protocol_type}`       | —                     | Retrieve protocol metadata: description, parameters, clinical references, and default configuration for the given type.                                                   |
| GET    | `/types`                      | —                     | List all available protocol types: `gamma`, `vagus`, `hrv`, `tinnitus`, `iaf`, `theta_gamma`, `ans`, `breath_pacer`.                                                      |
| POST   | `/iaf/estimate`               | `IAFEstimateRequest`  | Estimate individual alpha frequency from age and traits. Returns `iaf_hz`, personalized band boundaries, and an entrainment recommendation for the given cognitive state. |
| POST   | `/iaf/from-eeg`               | `IAFFromEEGRequest`   | Detect IAF directly from a raw EEG signal array using spectral peak detection. Returns `iaf_hz`, bands, and confidence.                                                   |
| POST   | `/theta-gamma/pac`            | `PACRequest`          | Measure phase-amplitude coupling (PAC) between theta phase and gamma amplitude in an EEG signal. Configurable center frequencies and bandwidth.                           |
| GET    | `/theta-gamma/modes`          | —                     | List available theta-gamma coupling modes with their default configurations.                                                                                              |
| POST   | `/ans/select`                 | `ANSSelectRequest`    | Select the optimal ANS protocol based on HRV metrics (RMSSD, SDNN, LF/HF) and the user's goal (balance, activation, or calming).                                          |
| GET    | `/ans/protocols`              | —                     | List all ANS protocol definitions with their parameters and target autonomic effects.                                                                                     |
| POST   | `/breath/start`               | `BreathStartRequest`  | Create a breath pacer session with the specified breathing pattern (e.g. `coherence`, `4-7-8`, `box`).                                                                    |
| GET    | `/breath/patterns`            | —                     | List all available breathing patterns with inhale/exhale/hold timing definitions.                                                                                         |
| POST   | `/sessions/start`             | `SessionStartRequest` | Start an ORM-persisted protocol session with the given type and optional configuration override.                                                                          |
| POST   | `/sessions/{session_id}/stop` | —                     | Stop a running protocol session. Returns 404 if the session is not found.                                                                                                 |
| GET    | `/sessions`                   | —                     | List recent protocol sessions. Accepts optional `limit` query parameter (default 20).                                                                                     |

## Request Models

**GammaRequest:**

``` json
{
  "duration_s": 30.0,
  "carrier_frequency": 250.0,
  "modulation_depth": 0.8,
  "include_binaural": true
}
```

**VagusRequest:**

``` json
{
  "duration_s": 30.0,
  "mode": "ssp_inspired",
  "intensity": 0.7
}
```

**HRVRequest:**

``` json
{
  "duration_s": 30.0,
  "breathing_rate": 6.0
}
```

**TinnitusRequest:**

``` json
{
  "duration_s": 30.0,
  "protocol": "notched_music",
  "tinnitus_frequency": 4000.0,
  "notch_width": 500.0
}
```

Supported `protocol` values: `notched_music`, `residual_inhibition`, `neuromodulation`.

**IAFEstimateRequest:**

``` json
{
  "age": 35,
  "meditation_experience": false,
  "cognitive_state": "resting"
}
```

`age` must be 5–100. `cognitive_state` accepts `resting`, `focused`, `relaxed`, `meditative`.

**IAFFromEEGRequest:**

``` json
{
  "signal": [0.12, -0.05, 0.33, "..."],
  "sample_rate": 256.0
}
```

**PACRequest:**

``` json
{
  "signal": [0.12, -0.05, 0.33, "..."],
  "sample_rate": 256.0,
  "theta_hz": 6.0,
  "gamma_hz": 40.0,
  "bandwidth": 2.0
}
```

**ANSSelectRequest:**

``` json
{
  "rmssd_ms": 42.0,
  "sdnn_ms": 55.0,
  "lf_power": 0.35,
  "hf_power": 0.25,
  "goal": "balance"
}
```

**BreathStartRequest:**

``` json
{
  "pattern": "coherence",
  "user_id": "anonymous"
}
```

**SessionStartRequest:**

``` json
{
  "protocol_type": "gamma",
  "config": {"carrier_frequency": 300.0}
}
```
