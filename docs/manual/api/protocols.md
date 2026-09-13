# Clinical Protocols

**Module:** `src/fluctara/api/v1/protocols.py` **Prefix:** `/api/v1/protocols`

The protocols API generates clinically referenced audio stimulation and manages protocol sessions. It covers eight protocol types: gamma entrainment (40 Hz), vagus nerve stimulation (SSP-inspired), HRV biofeedback breathing guides, tinnitus therapy (notched music, residual inhibition), individual alpha frequency (IAF) personalisation, theta-gamma coupling, autonomic nervous system (ANS) protocol selection, and breath pacing.

The four `/…/generate` routes return WAV audio through the durable render queue (see [Generated audio](#generated-audio)); session lifecycle management uses the ORM-backed `ORMProtocolSessionStore`.

For the underlying clinical evidence and protocol design rationale, see [Clinical Protocols](../theory/clinical-protocols.md).

## Endpoints

| Method | Path                          | Request Model         | Description                                                                                                                                                               |
|--------|-------------------------------|-----------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/gamma/generate`             | `GammaRequest`        | Queued. WAV of a carrier amplitude-modulated at 40 Hz, stereo with a 40 Hz binaural beat unless `include_binaural` is false.                                              |
| POST   | `/vagus/generate`             | `VagusRequest`        | Queued. Mono WAV of a 500 Hz carrier modulated by the mode's rhythm, peaking at `intensity`.                                                                              |
| POST   | `/hrv/generate`               | `HRVRequest`          | Queued. Mono WAV breathing pacer gliding 300–400 Hz once per breath at `breathing_rate` breaths/min.                                                                     |
| POST   | `/tinnitus/generate`          | `TinnitusRequest`     | Queued. Mono WAV of notched pink noise, pink masking noise, residual-inhibition bursts or brown noise.                                                                    |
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

Supported `protocol` values: `notched_music`, `residual_inhibition`, `masking`, `neuromodulation`.

### Generated audio

The four generate routes are queued generators under the admission and recovery contract of the [audio API](audio.md#audio-operation-admission-and-recovery): an Idempotency-Key is required, each new render reserves one `audio_generations` unit, and the answer is 200 with the WAV, 202 while rendering, 409 for a reused key with changed parameters, 428 without a key or 429 at capacity. Every render is 44.1 kHz 16-bit PCM, faded linearly over up to 30 s at each end (half the render when it is shorter) and rendered block by block. `duration_s` is greater than 0 and at most 3600.

| Route | Parameters and bounds | Signal |
|---|---|---|
| `gamma` | `carrier_frequency` 20–16 000 Hz, `modulation_depth` 0–1, `include_binaural` | `carrier · ½(1 + depth · sin 2π·40t)`; binaural adds the carrier left and a tone 40 Hz higher right at 0.3 each. Both ears share one scale, peak 0.8. |
| `vagus` | `mode`, `intensity` above 0 and at most 1 (output peak) | 500 Hz carrier modulated by: `ssp_inspired` 0.1 Hz swell, `low_frequency` 1 Hz, `anti_stress` a rhythm gliding 25 ± 1.5 Hz every 10 s, `anti_inflammatory` 10 Hz sounding one second in two. Sub-audio rhythms modulate an audible carrier because tones at those frequencies are inaudible. |
| `hrv` | `breathing_rate` 3–12 breaths/min | Tone gliding from 300 Hz up to 400 Hz and back once per breath, peak 0.3. |
| `tinnitus` | `protocol`, `tinnitus_frequency` 250–16 000 Hz, `notch_width` 50–2000 Hz | `notched_music`: pink noise with `tinnitus_frequency ± notch_width/2` removed, peak 0.6. `masking`: pink noise, `residual_inhibition`: pink noise for the first 10 s of every 30 s, `neuromodulation`: brown noise (1/f amplitude above 20 Hz); these peak at 0.3. |

These routes produce sound; they make no clinical-outcome claim. Their signals follow the CCW Phase 36 engine the routes were migrated from, which the migration had reduced to returning peak statistics without audio.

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
