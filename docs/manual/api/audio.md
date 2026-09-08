# Audio Generation

**Module:** `src/fluctara/api/v1/audio.py` **Prefix:** `/api/v1/audio`

The audio API generates binaural, monaural, isochronic, noise, carrier-mix, environmental-mix, and governed procedural-source packages. Compute routes are rate-limited (30 requests per 60 s), except the separately bounded ambient chunk transport below.

For the underlying synthesis theory, see [Audio Synthesis](../theory/audio-synthesis.md).

## Endpoints

### Studio generator settings

`GET /api/v1/audio/generators` requires authentication and returns
`schema_version: "audio-generators.v1"` and a `generators` map keyed by
`binaural`, `isochronic`, `noise`, `chaos`, `binaural/chaos`, and
`isochronic/chaos`. Each entry is the JSON Schema generated from the same
Pydantic request model used by its POST route. Numeric bounds, integer fields
and enums therefore follow server validation. This read-only catalogue does
not render audio or consume an audio generation allowance.

Studio supports those six entries and rejects unavailable, incomplete or
incompatible settings before submission. Its draft is separate from the
submitted request: each result retains its original parameters, revision and
configuration SHA-256. The client checks returned stereo PCM or IEEE float WAV structure,
sample rate, bit depth and frame-derived duration before exposing Play or
Download. This checks the digital file, not listening quality or biological
effects. The existing POST routes retain their authentication, rate limits
and generation accounting.

Cancellation stops the client waiting and discards late responses; it does
not guarantee that server computation stopped or reverse accounting. The
endpoint is additive: deploy the backend before the new Studio frontend.
An older backend leaves the new Studio unavailable with retry; restoring the
previous frontend requires no data migration. Drafts and results are ephemeral
and released when the account changes or the workspace unmounts.

### Render routes

| Method | Path                                                        | Request Model                                  | Description                                                                                                                                                                                             |
|--------|-------------------------------------------------------------|------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| POST   | `/binaural`                                                 | `BinauralRequest`                              | Generate a binaural beat audio file. Returns WAV data (44.1 kHz stereo). Left channel at carrier frequency, right channel at carrier + beat frequency.                                                  |
| POST   | `/isochronic`                                               | `IsochronicRequest`                            | Generate an isochronic tone with pulsed amplitude modulation. Mono output with raised-cosine edge smoothing.                                                                                            |
| POST   | `/noise`                                                    | `NoiseRequest`                                 | Generate a noise audio file. Supports white, pink, brown, blue, and violet spectra.                                                                                                                     |
| POST   | `/mix`                                                      | `MixRequest`                                   | Generate mixed audio combining carrier tone + noise + spatial positioning. Returns a single WAV file.                                                                                                   |
| POST   | `/environmental-mix`                                        | `EnvironmentalMixRequest`                      | Return carrier, environmental, and composite WAV stems plus a canonical objective carrier-preservation receipt. A pass is not evidence of audibility, unchanged impact, hardware fidelity, or efficacy. |
| GET    | `/soundscape-library`                                       | authenticated                                  | List seven active repository-owned procedural/synthetic source versions. `include_withdrawn=true` also exposes immutable withdrawal history.                                                            |
| GET    | `/soundscape-library/{source_id}/versions/{source_version}` | authenticated                                  | Resolve one exact version without silently following supersession.                                                                                                                                      |
| POST   | `/soundscape-library/build`                                 | `SoundscapeLibraryBuildRequest`; authenticated | Export deterministic mono PCM16, PCM24, and float32 WAV files plus a hash-bound source passport. Structural, provenance, quality, lifecycle, allocation, or carrier-receipt failure returns no package. |

## Request Models

### Ambient binary chunks

`POST /api/v1/audio/ambient/chunks` requires authentication and, for cookie authentication, the existing CSRF token. It returns `application/octet-stream` with `Cache-Control: private, no-store`. It does not restart or generate a carrier. Background playback and signal qualification remain client concerns.

The body uses `fluctara.ambient-chunk-request.v1` and contains `source_id`, exact `source_version`, `sample_rate_hz` (44100 or 48000), `start_frame`, `frame_count` (at most two seconds), `request_id`, `playback_epoch` and `selection_revision`. Unknown fields and unsafe/noninteger frame identities are rejected. The source version owns its seed and finite use window.

Wire layout: four-byte unsigned little-endian JSON-header byte length, UTF-8 header (at most 65536 bytes), then exactly `frame_count * 4` bytes of mono little-endian float32 PCM. Header schema `fluctara.ambient-chunk.v1` echoes the request identity, source kind, decimal-string seed, generator version, window, `channels=1`, `encoding=f32le` and raw `pcm_sha256`. The separate `source_manifest_sha256` identifies the native source record, not the raw PCM. The schemas live in `schemas/fluctara.ambient-chunk*.schema.json`.

The process-local sliding limits are 120 admissions per minute per authenticated principal and 1200 per process, with at most two active renders per principal and four per process. No render queue is admitted beyond these slots. Cancelled HTTP callers retain their slot until native work finishes. Multiple API workers multiply process-local limits. Aggregate observations contain no user identifiers.

Chunks do not consume the full-file `audio_generations` quota or the legacy 30/min audio throttle; the general daily HTTP quota still applies. Existing export quotas and other audio routes are unchanged. Responses use 404 for an unknown source/version, 410 for inactive sources, 422 for invalid intervals, 429 with `Retry-After` for admission limits and 503 for unavailable/invalid native output. Detected pre-render disconnects return 499 without admission.

::: fluctara.contracts.ambient_playback

::: fluctara.audio.ambient_chunks

## Captured-carrier interval qualification

The local command `tools/qualify_ambient_interval.py` accepts `--request` (versioned JSON), `--carrier` (channel-major little-endian float32: left then right) and `--output` (a new JSON evidence file). Use the project virtual environment. Exit code 0 means the exact interval passed; 2 means bed refusal or command input rejection. Existing evidence files are never overwritten.

Version 1 captures contain exactly two seconds at 44,100 or 48,000 Hz. The request binds its raw PCM SHA-256, source version, absolute source interval and declared probe frequencies. Isochronic probes require 2–100 Hz modulation; slower cases use version 2 (`fluctara.ambient-qualification-request.v2`). Version 2 requires at least two seconds and four periods of the declared pulse or binaural beat, rounded up to whole sample frames. Its range is 0.1–100 Hz and at most forty seconds: a 0.1 Hz measurement requires forty seconds. Four periods define the measurement window, not evidence of biological efficacy or general runtime qualification. Arbitrary longer sessions still need separate admission evidence.

The native source is assembled from contiguous, at-most-two-second chunks; the network playback contract and buffers do not change. Results bind all chunks in `source_intervals`; `source` retains the first chunk's metadata. Version 2 returns `fluctara.ambient-qualification.v2`. Unknown, inactive and out-of-window sources are refused. Capture memory is bounded by forty seconds, not session duration. The largest accepted carrier payload is 15,360,000 bytes at 48 kHz; the CLI may read one additional byte to detect oversized input.

Carrier gain is fixed at unity. The policy first checks the sum of carrier and bed absolute peaks against -1 dBFS, then uses the native mixer's -1 dBTP ceiling, 6 dB spectral margin, and (for isochronic audio) 6 dB temporal margin. Native gain, phase, frequency and reconstruction checks remain unchanged. The library and mixer must produce identical scaled bed samples; the native receipt must verify and bind the supplied carrier bytes.

This is evidence for the native sum of captured pre-output samples and one stationary bed, not permission to enable a runtime overlay. A pass does not qualify other frames, output routes, level ramps, scene overlaps or source crossfades. Declared probe frequencies do not prove synthesis provenance. Browser composite hashes, hardware delivery, audibility and biological effects are not claimed. No new HTTP route is introduced by this command.

::: fluctara.audio.ambient_policy

### Aggregate captured-window observations

`fluctara.ambient-window-request.v1` accepts a captured post-route stereo window and up to 64 uniquely named binaural/isochronic probes. Each probe runs over the entire aggregate, including samples containing multiple scenes. The window requires 2–40 seconds and at least four periods of every declared cycle. These duration checks do not establish four periods within each individual scene. Short transition-specific margins require separate analysis.

Use the same qualification command with `--capture-metadata PATH`. The exact nonempty metadata bytes are bounded to 65,536 bytes and must match `capture_metadata_sha256`. This binds documentary provenance; the command does not interpret or attest the plan, phase map or route receipts in that file. `carrier_pcm_sha256` independently binds the actual channel-major f32le PCM. The two `bed_route_gain_db` values express fixed output-channel attenuation after the independent `bed_gain_db`. Both must be between -120 and 0 dB. The captured carrier is never scaled again. Time-varying output routes and master ramps cannot be represented by these two constant values.

The result schema is `fluctara.ambient-window-observation.v1` with authority `aggregate_window_observations_not_scene_or_runtime_permission`. A pass means the exact native sum passed all declared whole-window probes and unchanged peak/reconstruction gates. It does not prove per-scene isolation, local masking through every fade, browser composite identity or permission for later frames. Legacy qualification requests reject supplied window metadata rather than silently applying their pre-output interpretation to a post-route capture.

::: fluctara.contracts.ambient_qualification

::: fluctara.audio.ambient_admission

**BinauralRequest:**

``` json
{
  "carrier_hz": 400.0,
  "beat_hz": 10.0,
  "duration_s": 60.0,
  "amplitude": 0.8
}
```

**IsochronicRequest:**

``` json
{
  "carrier_hz": 340.0,
  "pulse_hz": 10.0,
  "duty_cycle": 0.5,
  "duration_s": 60.0,
  "amplitude": 0.8
}
```

**NoiseRequest:**

``` json
{
  "color": "pink",
  "duration_s": 60.0,
  "amplitude": 0.15
}
```

Supported `color` values: `white`, `pink`, `brown`, `blue`, `violet`.

**MixRequest:**

``` json
{
  "carriers": [
    {
      "type": "binaural",
      "carrier_hz": 400.0,
      "beat_hz": 10.0,
      "amplitude": 0.25
    }
  ],
  "master_amplitude": 0.85,
  "ramp_seconds": 2.0,
  "duration_s": 300.0,
  "sample_rate": 48000,
  "bit_depth": 24
}
```

## Soundscape Source Library

The `2026.07.30` library contains rain, forest, stream, ocean, wind, fire, and night textures generated by `fluctara-procedural-environment-v1`. Every record says `source_class=procedural_synthetic` and `field_recording=false`. Capture location and microphone are therefore `null`; the API never fabricates natural-capture or third-party licence provenance.

Source versions define immutable seeds, generator identity, edits, lifecycle, approved use window, absent loop points, semantic/startle exclusions, accessibility labels, and supported codec variants. Absolute-frame synthesis uses continuation rather than a repeated loop. The passport reports exact one-second PCM block identity only; it does not convert that observation into an audible-repetition claim.

**SoundscapeLibraryBuildRequest:**

``` json
{
  "source_id": "procedural-gentle-rain",
  "source_version": "1.0.0",
  "sample_rate_hz": 48000,
  "start_frame": 0,
  "duration_seconds": 10.0,
  "purpose": "standalone_asset"
}
```

`standalone_asset` exports are explicitly not qualified for a programme mix. `programme_mix` requires an intact, passing `fluctara.environmental_mix_receipt.v1` bound to the exact source identity, seed, algorithm, and source PCM hash. Even then, the status is objective signal preservation only; human non-interference remains a separate release gate. To obtain a bindable receipt through the public API, set `soundscape_source_id` on `POST /environmental-mix` to one of the seven active library IDs. The route then resolves the immutable kind and seed server-side; the older `soundscape_kind` and `seed` fields remain the unqualified compatibility path.

The package contains deterministic `wav_pcm_s16le`, `wav_pcm_s24le`, and `wav_ieee_float32le` variants. Each codec observation reports decoded-sample error and is not a perceptual-transparency claim. The passport also embeds the Rust build manifest, v2 Audio Quality Kernel receipt, provenance, source and container hashes, loudness, true peak, spectrum, channel count, duration, transient/repetition observations, accessibility labels, and carrier boundary.

## Schema and Fixture

- `schemas/fluctara.soundscape-library.v1.schema.json` is Draft 2020-12.
- `tests/fixtures/soundscape_library_v1_examples.json` pins catalogue identities and exact Rust, quality, passport, and archive hashes.

## Python API

### EBU Mode Loudness and Rate Profiles

The file-based EBU Mode surface reports integrated, maximum momentary, maximum short-term and loudness-range observations with explicit channel roles. True-peak conformance is deliberately fail-closed outside the validated 48 kHz profile. The supported 44.1, 48, 88.2, 96 and 192 kHz native rate profiles do not imply that the 48 kHz EBU corpus validates every rate family. The referenced test sequences are © EBU; FLUCTARA does not distribute the licensed corpus.

::: fluctara.audio.conformance

::: fluctara.audio.rate_profiles

### Local Bring-your-own-track Analysis

`fluctara.audio.track_analysis.analyse_track` reads one bounded regular local WAVE and returns objective loudness, sample/true peak, DC, silence, spectrum, channel and caller-declared seam observations. The module performs no network request, stores no input after return, omits the local path and raw samples from its report, and invokes no codec subprocess. A content digest and an optional audio fingerprint remain identifying derivatives and should be handled as user data.

Version one deliberately accepts only RIFF/WAVE PCM16, PCM24 and IEEE-float32. Unsupported containers fail closed instead of being handed to an external parser. Callers may tighten the 256 MiB, two-hour and 128-seam caps through `TrackAnalysisLimits` but cannot raise them.

``` bash
PYTHONPATH=src python tools/track_analyser.py recordings/example.wav \
  --seam-frame 48000 \
  --reference downloads/owned-programme-reference.json
```

The default output is a colour-free labelled text summary suitable for a terminal or screen reader. Add `--output-format json` for the closed machine-readable report.

The optional reference comparison uses the offline programme-authenticity contract. Similarity remains candidate triage, never proof of authorship, ownership, purchase, entitlement or copyright status. All metrics are engineering observations rather than therapeutic-quality, efficacy, safety or audibility evidence. The closed Draft 2020-12 wire contract is `schemas/fluctara.track-analysis-report.v1.schema.json`.

::: fluctara.audio.track_analysis

::: fluctara.audio.soundscape_library
    options:
      show_if_no_docstring: true

## Commercial Audio Candidate Gate

`tools/audio_release_gate.py` applies the same fail-closed quality and exact approved-master checks to generated, manual-upload, UI-upload, and migration sources at every commercial tier. The `build` command writes only `master.wav` and `release-receipt.json` into a new candidate directory; it does not publish, sell, deploy, tag, or otherwise release the asset.

The receipt binds the closed request, programme and asset identities, programme passport hash, quality configuration and receipt, decoded and container audio hashes, exact gate/kernel source hashes, runtime versions, and output bytes. Verification rejects unknown fields, modified or rehashed semantic links, unexpected files, and symlinks. `rollback` moves a verified candidate into recoverable custody without deleting the master. `verify-rollback` checks the release and rollback receipts together with the retained bytes.

The gate records objective digital-signal evidence only. It does not establish listening acceptance, audibility, sound pressure at the ear, hearing safety, efficacy, EBU conformance, publication approval, or sale authority.

For a complete sellable-file candidate, the audio receipt is embedded by [Programme Catalogue](programmes.md) into a programme build manifest and must bind the same `programme_id`, version, asset, release ID, passport hash, and exact master bytes. Public YouTube or audiovisual samples remain platform-transcoded previews; they are never substitutes for the authenticated commercial WAV.

::: fluctara.audio.release
