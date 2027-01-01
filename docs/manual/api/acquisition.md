<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — acquisition documentation
-->

# Acquisition provenance and data quality

`fluctara.devices.acquisition.AcquisitionMonitor` assesses canonical `fluctara.frame.v1` signal frames without reading physiological values or issuing output. It is a Python, read-only, opt-in sidecar for adapters and replay. BIO-02 uses it in an authenticated fixed synthetic EDF replay and a user-facing trace, but it is **not** connected to the live orchestrator or a signal storage table. The existing `/api/v1/devices/data` compatibility projection is not a quality-qualified acquisition API. An attached, qualified physical acquisition path was not available for this change.

## Contract and boundary

Call `observe(frame, stream_key=..., arrival_ns=..., arrival_epoch_id=..., retention_policy_ref=...)` on each frame at a trusted receiving boundary. `arrival_ns` must be a host monotonic observation in nanoseconds; `arrival_epoch_id` identifies that host clock epoch. It is not taken from an EDF or the frame's producer clock. The result has schema `fluctara.acquisition-observation.v1` and no sample values.

| Field | Meaning and refusal boundary |
| --- | --- |
| `source_time` | Exactly the producer's declared `TimePoint`, including role, origin, clock domain, epoch, ticks, sequence and uncertainty. It may be synthetic or host receipt. |
| `acquisition_time` | Set only if that point declares both `source_device` and `device_measured`. A host-receive, corrected, wall or synthetic clock cannot become measured acquisition time. This is provenance, not clock calibration proof. |
| `arrival_time` | Separate host-monotonic epoch and ticks supplied by the caller. Uncertainty remains unknown (`null`); do not infer latency by subtracting different clocks. |
| `channels` | Existing IDs, UCUM units, measure IDs, axes and optional body site from the canonical frame. An absent site is unknown, not scalp position. |
| `authorization_refs`, `calibration_refs` | Existing versioned references, never invented by the monitor. A reference is not proof that consent or calibration is currently valid. |
| `retention_policy_ref` | Caller-supplied reference, or `null`. `null` grants no persistence permission. This sidecar writes no data. |
| `missing`, `quality`, `state` | Explicit source missing spans/quality plus transport-continuity classification. None is a physiological diagnosis. |

The states are `contiguous`, `new_epoch`, `explicit_missing`, `sequence_gap`, `duplicate`, `duplicate_conflict`, `out_of_order`, `clock_regression`, `unsequenced`, `invalid_quality`, and `invalid_frame`. Duplicate/conflict/reordered/bad frames do not advance the ordering cursor. A sequence gap is not reconstructed or filled. The first ordered frame is `contiguous` only relative to an empty monitor, not proof of upstream completeness. An epoch change is explicit; a return to an earlier observed epoch is out of order. Valid producer-side timestamps are checked for regression *within an epoch*, but continuity alone never certifies a physical clock. The monitor remembers at most `max_streams` streams and refuses a further one. It remembers 16 epochs of each stream: a device starts an epoch each time it is paired, and the seventeenth replaces the oldest, which would then count as new if it returned. It does not buffer signal samples. It is process-local; restart loses its cursor, so a new process cannot certify cross-restart continuity.

A frame is `invalid_quality` when the producer marks the whole frame or any of its channels as invalid. A caller that does without some channels names them in `spare_channels`; an invalid mark on one of those leaves the state alone, unless every channel is invalid. The mark stays in `quality`. The closed-loop coordinator spares the channels that its loop does not read: not one bound to the oscillator model, not a beat interval, not the first EEG channel while a scorer is attached, and none at all while an artefact pipeline cleans the channels together.

The canonical frame contract is the owner of timestamp, channel, calibration, consent and quality fields. `SignalFrameFactory` owns adapter production. `AcquisitionMonitor` adds only a value-free assessment; no parallel frame schema, database migration or Rust mirror is introduced. The existing `DeviceOrchestrator` still projects frames to legacy latest-data/biometrics/closed-loop consumers and must not be represented as quality-gated by this sidecar. Qualification and active-sensing policies remain separate authorities.

## Adapter and data-flow matrix

| Source and transport | Format and adapter | Acquisition/arrival truth | Quality, store and UI status |
| --- | --- | --- | --- |
| Versioned synthetic EDF replay | EDF-16 file → `EdfReader` → `ReplayDevice` → canonical float64 channel-major frames | Simulation role/source ticks; caller-supplied host arrival; no measured device time | Deterministic replay, sidecar, authenticated read-only API and optional UI trace exercised. No signal persistence. Not a patient or hardware test. |
| Generated EEG/HR source | Server generator → `SyntheticDevice` → canonical frames | Synthetic time; no device acquisition | Simulated/unqualified. Existing device routes may show values; never physical measurements. |
| OpenBCI Cyton USB/BrainFlow; Muse 2/S BLE/BrainFlow; Neurosity Crown local-network/BrainFlow | BrainFlow board → `BrainFlowAdapter` → canonical frames | Host-receive time unless separately evidenced device clock; no physical device time claimed | Adapters implemented but not hardware-qualified. Actual SDK/board and owner-scoped capability required; runtime may refuse. Sidecar not yet wired to live flow or UI. |
| LSL inlet | `pylsl`/native `liblsl` → `LslAdapter` → canonical frames | LSL source timestamp is not promoted to device-clock authority; receive clock remains distinct | Adapter exists, optional runtime dependency and stream required. No device qualification; not a catalogue-wide hardware claim. |
| Browser Web Bluetooth/Serial, Emotiv Cortex, vendor cloud/companion integrations | Catalogue paths and some compatibility/normaliser classes | No verified sample timestamp when transport is unavailable | Unsupported, operator-access-required, or not integrated per `/api/v1/devices/catalog`; no live acquisition. A normaliser/session is not a physical connection. |

The catalogue is the authoritative per-device transport-status inventory; its names include `polar_h10` and `polar_verity` **devices**, unrelated to the POLAR payment provider. This matrix is not an availability guarantee. The raw source → adapter → canonical timestamp/quality → monitor mapping reaches only the fixed replay endpoint/UI, not the live device flow or a quality-gated signal store. Existing latest-data and compatibility routes must not be described as delivering monitored quality. `docs/manual/api/devices.md` describes those routes and legacy representations.

## Fixture and privacy flow

The replay fixture is `tests/fixtures/acquisition_replay_v1.json`, schema `fluctara.acquisition-replay-fixture.v1`, SHA-256 `93b18326ab953d5276d4d90694e5dff3bf0a97dda9e052c1396853d2950428d4`. It is hand-authored deterministic synthetic EEG, contains no human recording, and is licensed under the repository AGPL-3.0-or-later/commercial terms. The integration test writes an EDF-16 file in a temporary directory, checks exact digital samples through the real EDF reader, then checks exact physical samples, sequence and synthetic ticks through `ReplayDevice`. It checks duplicate, reordering, gap and malformed states separately; no generated trace is human efficacy evidence.

The package contains a byte-for-byte reproducible 800-byte EDF at `src/fluctara/biometrics/data/synthetic_observation_v1.edf`, SHA-256 `f10df1cdc2db8c38327263f7040edac8e49dca6dd2cbbdd319947ca11043ba6d`, generated by `.venv/bin/python -m tools.generate_bio_observation_fixture` from the versioned source above. The authenticated replay route checks this digest before reading. Its 8 Hz sample rate has a 4 Hz Nyquist limit: raw samples, source-relative time and transport quality can be displayed, but alpha/gamma or other ordinary EEG spectral/clinical interpretation cannot be computed from this fixture. The route captures a separate host-monotonic arrival on each request; its uncertainty remains unmeasured. It persists no sample. The app shows no replay trace while disconnected, and removes the trace on disconnect. Source-clock gaps are not interpolated. See [biometrics](biometrics.md) for the API/UI and privacy-rights boundary.

For future live use: an owner-scoped capability and purpose/consent decision must precede capture; adapter emits a canonical frame with explicit privacy class and references; the receiving boundary records arrival separately and assesses quality; only a separately authorised retention policy may persist raw frames or sidecars. Existing retained health observations, their consent records and export/deletion remain under the health-data/privacy authorities, not this replay. No acquisition observation may trigger actuation.

## Offline EDF and WFDB reader contracts

Offline replay and DSP validation read recorded biosignal files through two dependency-free readers that fail closed on malformed headers, invalid channel indices, boolean bounds, and truncated sample payloads:

- `fluctara.replay.edf.EdfReader` reads 16-bit EDF and EDF+ recordings and rejects 24-bit BDF files with `NotImplementedError`. Header parsing requires a complete 256-byte fixed header and per-signal header block, `n_signals >= 1`, `header_bytes == 256 * (n_signals + 1)`, `n_records >= 0`, finite `record_duration_s > 0`, `samples_per_record >= 1`, and finite `physical_min` and `physical_max` bounds; truncated sample sections fail on open with `ValueError`. `sample_rate`, `n_samples`, `read_physical`, and `read_digital` require an integer `signal` in `[0, n_signals)` (rejecting negative indices and booleans) and integer window bounds (`start`, `count`).
- `fluctara.replay.wfdb.WfdbReader` reads single-`.dat` PhysioNet WFDB records in formats `16` and `212` and rejects mixed formats, unsupported formats, and multi-file records with `NotImplementedError`. Header parsing skips blank lines and comment lines (including indented `#` comments) and requires a well-formed record line (`n_signals >= 1`, finite `sample_rate > 0`, `n_samples >= 0`) and per-signal lines with finite `gain >= 0` (where `0` selects the WFDB default `200.0` adu/mV). `sample_rate`, `n_samples`, `read_physical`, and `verify_checksum` require an integer `signal` in `[0, n_signals)` (rejecting negative indices and booleans), `read_physical` requires integer window bounds, and truncated `.dat` sample payloads raise `ValueError`.

## Offline HRV reports

`fluctara.replay.validate_hrv` reads the selected ECG channel of a WFDB recording. Its minimum is 20 detected peaks, which give 19 intervals. With no intervals the detector cannot distinguish one peak from none. For shorter recordings with at least one interval, the refusal includes the detected peak count.

`HrvValidationReport.n_beats` counts peaks in the selected sample window. The default analyser retains the latest 300 accepted intervals. A caller can supply a different analyser through `dsp`.

Use `HrvValidationReport.from_metrics` to check existing readings with the same rules. Supply the recording name, channel label, detected beat count and sample rate in hertz. The five required keys are `mean_hr_bpm`, `rmssd_ms`, `sdnn_ms`, `hf_power` and `lf_hf_ratio`. A non-finite reading makes both `all_finite` and `within_bounds` false. The range check uses 20 through 300 for mean heart rate, strictly positive RMSSD and SDNN, and non-negative HF power and LF/HF. These are software checks on the reported values.
