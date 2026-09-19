# Acquisition provenance and data quality

`fluctara.devices.acquisition.AcquisitionMonitor` assesses canonical `fluctara.frame.v1` signal frames without reading physiological values or issuing output. It is a Python, read-only, opt-in sidecar for adapters and replay. It is **not** yet connected to the live orchestrator, a storage table, or a user-facing trace; those are BIO-02 work. The existing `/api/v1/devices/data` compatibility projection is not a quality-qualified acquisition API. An attached, qualified physical acquisition path was not available for this change.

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

The states are `contiguous`, `new_epoch`, `explicit_missing`, `sequence_gap`, `duplicate`, `duplicate_conflict`, `out_of_order`, `clock_regression`, `unsequenced`, `invalid_quality`, and `invalid_frame`. Duplicate/conflict/reordered/bad frames do not advance the ordering cursor. A sequence gap is not reconstructed or filled. The first ordered frame is `contiguous` only relative to an empty monitor, not proof of upstream completeness. An epoch change is explicit; a return to an earlier observed epoch is out of order. Valid producer-side timestamps are checked for regression *within an epoch*, but continuity alone never certifies a physical clock. The monitor bounds retained streams and epochs and refuses capacity exhaustion; it does not buffer signal samples. It is process-local; restart loses its cursor, so a new process cannot certify cross-restart continuity.

The canonical frame contract is the owner of timestamp, channel, calibration, consent and quality fields. `SignalFrameFactory` owns adapter production. `AcquisitionMonitor` adds only a value-free assessment; no parallel frame schema, database migration or Rust mirror is introduced. The existing `DeviceOrchestrator` still projects frames to legacy latest-data/biometrics/closed-loop consumers and must not be represented as quality-gated by this sidecar. Qualification and active-sensing policies remain separate authorities.

## Adapter and data-flow matrix

| Source and transport | Format and adapter | Acquisition/arrival truth | Quality, store and UI status |
| --- | --- | --- | --- |
| Versioned synthetic EDF replay | EDF-16 file → `EdfReader` → `ReplayDevice` → canonical float64 channel-major frames | Simulation role/source ticks; caller-supplied host arrival; no measured device time | Deterministic replay and sidecar exercised. No persistence or UI. Not a patient or hardware test. |
| Generated EEG/HR source | Server generator → `SyntheticDevice` → canonical frames | Synthetic time; no device acquisition | Simulated/unqualified. Existing device routes may show values; never physical measurements. |
| OpenBCI Cyton USB/BrainFlow; Muse 2/S BLE/BrainFlow; Neurosity Crown local-network/BrainFlow | BrainFlow board → `BrainFlowAdapter` → canonical frames | Host-receive time unless separately evidenced device clock; no physical device time claimed | Adapters implemented but not hardware-qualified. Actual SDK/board and owner-scoped capability required; runtime may refuse. Sidecar not yet wired to live flow or UI. |
| LSL inlet | `pylsl`/native `liblsl` → `LslAdapter` → canonical frames | LSL source timestamp is not promoted to device-clock authority; receive clock remains distinct | Adapter exists, optional runtime dependency and stream required. No device qualification; not a catalogue-wide hardware claim. |
| Browser Web Bluetooth/Serial, Emotiv Cortex, vendor cloud/companion integrations | Catalogue paths and some compatibility/normaliser classes | No verified sample timestamp when transport is unavailable | Unsupported, operator-access-required, or not integrated per `/api/v1/devices/catalog`; no live acquisition. A normaliser/session is not a physical connection. |

The catalogue is the authoritative per-device transport-status inventory; its names include `polar_h10` and `polar_verity` **devices**, unrelated to the POLAR payment provider. This matrix is not an availability guarantee. The raw source → adapter → canonical timestamp/quality → optional monitor mapping stops before a quality-gated store/UI. Existing latest-data and compatibility routes must not be described as delivering monitored quality. `docs/manual/api/devices.md` describes those routes and legacy representations.

## Fixture and privacy flow

The replay fixture is `tests/fixtures/acquisition_replay_v1.json`, schema `fluctara.acquisition-replay-fixture.v1`, SHA-256 `93b18326ab953d5276d4d90694e5dff3bf0a97dda9e052c1396853d2950428d4`. It is hand-authored deterministic synthetic EEG, contains no human recording, and is licensed under the repository AGPL-3.0-or-later/commercial terms. The integration test writes an EDF-16 file in a temporary directory, checks exact digital samples through the real EDF reader, then checks exact physical samples, sequence and synthetic ticks through `ReplayDevice`. It checks duplicate, reordering, gap and malformed states separately; no generated trace is human efficacy evidence.

For future live use: an owner-scoped capability and purpose/consent decision must precede capture; adapter emits a canonical frame with explicit privacy class and references; the receiving boundary records arrival separately and assesses quality; only a separately authorised retention policy may persist raw frames or sidecars; UI must preserve provenance, units and gaps and show disconnected/unavailable instead of inventing a trace. Withdrawal, deletion, account switching and export are BIO-02 acceptance work, not delivered by this contract. No acquisition observation may trigger actuation.
