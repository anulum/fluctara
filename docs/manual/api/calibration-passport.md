# Calibration Passport

The calibration passport holds an account's own measurements that personalise playback and simulation: the individual alpha frequency (IAF), the resonance breathing rate, per-ear hearing thresholds, the headphone channel check, a tinnitus match, and a link to an instrument-measured display profile. Every component records how it was obtained, when, and from which record.

**Module:** `src/fluctara/api/v1/calibration_passport.py` **Prefix:** `/api/v1/calibration`

| Method | Path | Request model | Description |
|---|---|---|---|
| GET | `/passport` | --- | The caller's current passport as `{"passport": ...}`, or `{"passport": null}` before the first revision. Needs no privacy choice (owner inspection). |
| POST | `/passport` | `CalibrationPassportInput` | Append a complete new revision. Needs an active `PUR-PERSONALISE` choice (`403 privacy_choice_required` otherwise); `expected_revision` is the revision the client read (`409` when stale); a repeated `idempotency_key` replays its first result (`409` when reused with another body). |
| DELETE | `/passport` | --- | Delete the caller's passport; `{"deleted": false}` when there was none. |
| POST | `/passport/iaf-from-eeg` | `EegIafRequest` | Measure the alpha frequency from one resting EEG channel (`signal`, 512–262 144 samples; `sample_rate` 64–2048 Hz) and record it as `measured_eeg` with the recording's content address (`eeg.sha256:…`). Needs `PUR-BIOMETRIC` and `PUR-PERSONALISE`; `422` and no write when no alpha peak rises above the 1/f background. The detector's prominence score is not stored as a confidence. |

## Components and provenance

| Component | Values | Provenance |
|---|---|---|
| `iaf` | `iaf_hz` (6–14), optional `confidence` | `measured_eeg` (server only), `population_estimate`, `user_entered` |
| `breath_resonance` | `frequency_hz` (0.04–0.15) | `measured_hrv_sweep` (server only), `user_entered` |
| `hearing` | `output_device_label`, per ear and tone `threshold_dbfs` (−120–0 dBFS, 125–16 000 Hz) | `behavioral_psychophysics` |
| `headphones` | left heard, right heard, phase check passed, mono downmix detected | `behavioral_check` |
| `tinnitus` | `matched_frequency_hz`, optional `loudness_dbfs` | `behavioral_match`, `user_entered` |
| `display` | `visual_calibration_profile_id` of the caller's own display profile (`404` otherwise) | `instrument_measured` |
| `audio_loopback` | `output_device_label`, `sample_rate_hz`, `probe_kind` (`golay_pair_2048` / `mls_2047`), median & max round-trip ms, `jitter_ms`, `peak_to_sidelobe_db`, `upper_bound_admitted`, `refusal_reason`, digest-bound `timing_report` (`EvidencePhase.LOOPBACK`) | `user_attested_loopback` |

Every component carries `measured_at` (UTC; not more than five minutes ahead of the server clock) and an optional
`source_record_id`.

`measured_eeg` and `measured_hrv_sweep` are written only by the server, from measurement records it holds. A client
may carry such a component forward unchanged from the current revision; introducing or changing one is refused with
`409`. Replacing it with a typed value is allowed and is labelled `user_entered`. A revision reports
`calibrated_anchors: true` only when the alpha frequency is `measured_eeg` **and** the breathing rate is
`measured_hrv_sweep`; behavioural components never set it.

## Measured sources

- **Alpha frequency:** `POST /passport/iaf-from-eeg` (above).
- **Breathing rate:** a breath-pacer resonance sweep (`/api/v2/breath-pacer/resonance/test/...`) that completes with
  every tested rate measured writes its optimum as `measured_hrv_sweep` (source `breath.resonance-test:<test id>`),
  when the caller holds `PUR-BIOMETRIC` and `PUR-PERSONALISE`. With the same two choices a partly measured sweep
  still stores its optimum as the breath pacer's resonance frequency, but it is not a measured anchor; without them
  the sweep reports its optimum and keeps nothing.

Saving any IAF (including a manual value or population estimate) or carrying
forward a measured breathing rate requires both `PUR-BIOMETRIC` and
`PUR-PERSONALISE`. A manual breathing rate alone needs only `PUR-PERSONALISE`.

The EEG endpoint checks both choices before analysing the signal and again
before saving the result. If either choice changes during analysis, the
server returns HTTP 403 with `privacy_choice_required` and writes no revision.
The reason is `withdrawn` after withdrawal or `choice_changed` if permission
has since been granted again. A new grant requires a fresh request.

Both sources are biometric. `PUR-BIOMETRIC` follows the retention profile `RET-BIOMETRIC` (owner decision
2026-11-19: delete without undue delay after withdrawal, session end or account closure): withdrawing it writes a new
revision without IAF and measured breathing rate and keeps every other component, and later
measurements are refused until the choice is granted again.

The REST breathing sweep checks both choices again before saving its result.
A change to either decision during the final score prevents the passport
update, even if the user grants the same permission again before scoring ends.

## Custody

Hearing thresholds, an alpha frequency and a breathing rate are health-adjacent, so the passport is sealed at rest
(`FLUCTARA_PHI_ENCRYPTION_KEY`), stored per account with its owner, and reached by privacy export and erasure through
the generic store component. The record keeps the 50 most recent idempotency keys. Hearing thresholds are relative to
the measured output device (dB re full scale), not audiometric dB HL, and no component is a diagnosis.

## In the app

The `fluctara-app` page `/calibration` (Account) reads, saves and deletes the passport. It runs a headphone check
(left-only, right-only and opposite-phase tones; hearing both channels but not the opposite-phase tone records a mono
downmix), an adaptive per-ear threshold staircase at 1000, 2000, 4000 and 500 Hz, and an optional tinnitus match, with
every probe tone capped at −20 dB re full scale. A tone not heard at that ceiling is not stored. Each save is a new
revision against the revision the page read and carries the server-measured components forward unchanged; a missing
`PUR-PERSONALISE` choice is shown with a link to Privacy and data. The page does not upload EEG.

The page also runs the breath pacer's resonance sweep (`/api/v2/breath-pacer/resonance/test/*`) with a Web Bluetooth
heart-rate strap: it paces each stage as the server prescribes, sends the beat-to-beat intervals in five-second batches,
and afterwards reads the passport to say whether the sweep was recorded as `measured_hrv_sweep`. Links to an
instrument-measured display profile are made from the same page.

## Acoustic round-trip loopback (conservative upper bound)

The `/calibration` page also provides a guided 3-second complementary Golay (`L = 2048`) or 11-stage MLS (`L = 2047`) acoustic loopback check capped at −20 dBFS. Because acoustic loopback observes **round-trip (output + input)** latency rather than isolated one-way output delivery, the measured value is recorded explicitly as a **conservative upper bound**: when median and maximum round-trip latency are both strictly below `40.0 ms`, multi-run jitter is `<= 5.0 ms`, and peak-to-sidelobe SNR is `>= 18.0 dB`, true one-way output latency is guaranteed below `40.0 ms`. Wired-headphone listeners are instructed to hold one earcup against the microphone during the 3-second chirp so headphones—not speakers—are measured. Microphone audio stays strictly local in the browser WebAssembly engine and is never uploaded.

Because the check executes on the client device, `audio_loopback` carries `provenance: "user_attested_loopback"` alongside its canonical SHA-256-bound `fluctara.timing-qualification.v1` (`phase: "loopback"`) report. It never claims hardware cryptographic attestation, never sets `calibrated_anchors`, and is validated server-side against the conservative `< 40 ms` / `>= 18 dB` / `<= 5 ms` invariants before persistence.
