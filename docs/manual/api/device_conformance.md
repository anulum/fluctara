<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — device conformance documentation
-->

# Adapter Replay Conformance

The adapter conformance kit validates deterministic replay behaviour against canonical frames, capability lifecycle events and delivery receipts. A passing result is labelled `replay` and fixes `qualification_boundary=replay_conformance_only_not_hardware_qualification`. It is not evidence that a physical device, firmware, operating system, site, calibration, actuator, protocol, safety state, scientific measure or human effect is qualified.

## Contracts

Rust owns the wire records in `fluctara-types::conformance`. Python mirrors them in `fluctara.contracts.conformance`. The discovery schema is `schemas/fluctara.conformance.v1.schema.json`.

`fluctara.adapter-conformance-suite.v1`  
Binds one adapter/version to a replay-authority capability descriptor, canonical signal frames, monotonic lifecycle events, optional delivery receipts and expected pathology decisions.

`fluctara.adapter-conformance-receipt.v1`  
Binds the exact suite, capability, every frame, every delivery receipt, lifecycle outcome and pathology finding with canonical SHA-256 digests. The final digest is calculated with its own field set to 64 zeroes.

## Required Signal Scenarios

Every suite containing signal frames declares each scenario exactly once:

| Scenario          | Reference outcome   | Meaning                                                               |
|-------------------|---------------------|-----------------------------------------------------------------------|
| `corrupt_payload` | `rejected`          | Non-finite or structurally corrupt samples fail canonical validation. |
| `rate_drift`      | `detected`          | Frame rate outside the descriptor's observed interval is reported.    |
| `gap`             | `accepted_explicit` | Bounded missingness remains in `SignalFrame.missing`.                 |
| `reorder`         | `detected`          | Tick or sequence regression inside one epoch is reported.             |
| `clock_reset`     | `accepted_explicit` | A reset is accepted only with a changed epoch identifier.             |

The reference fixture also replays permission loss, disconnect and reconnect through `fluctara.devices.capability.CapabilityDiscoveryService`. Receipt components are parsed by the existing delivery contract and separately hashed.

## Plug-in Protocol

An arbitrary sensor or actuator adapter implements `fluctara.devices.conformance.ConformanceAdapter`:

`adapter_id` and `adapter_version`  
Stable implementation identity. Marketing names do not supply authority.

`capability_descriptor()`  
Exact replay-observed descriptor with `authority=replay`.

`signal_frames()`  
Canonical `fluctara.contracts.frames.SignalFrame` values for sensors. A receipt-only actuator adapter may yield none.

`lifecycle_events()`  
Monotonic permission, disconnect and reconnect events.

`delivery_receipts()`  
Canonical delivery evidence for actuators; sensor-only adapters may yield none.

`fluctara.devices.conformance.suite_from_adapter` captures the plug-in. `fluctara.devices.conformance.run_conformance_suite` runs the deterministic checks. Exact hardware-tuple claims remain in the separate [Qualification Registry](qualification.md) registry and are never inferred here.

Capture validates and copies each record before requesting the next one,
so an adapter can reuse its buffers. It reads at most one record past
each collection limit to detect excess input without draining the source.
The runner validates the complete suite again before replaying any events.
If the suite no longer meets the contract, it raises a validation error
without issuing a receipt.

A valid suite can still fail a scenario. For example, the canonical frame
validator rejects a non-finite sample. If the suite expects detection alone,
the receipt records the rejection and marks that scenario as failed.
`verify_conformance_receipt` checks the consistency of the receipt. Read
`receipt.passed` separately to learn whether the observations matched.

## Canonical Adapter Frames

`ReplayDevice`, `SignalReplay.frames()`, `BrainFlowAdapter` and `LslAdapter` emit canonical signal frames. Replay is explicitly simulated, including a BrainFlow recording replayed through `BrainFlowPlayback` (source kind `brainflow.playback.*`). BrainFlow and LSL use host-monotonic receipt time unless a separate clock authority exists; LSL source timestamps are therefore not promoted to device time.

The device orchestrator and closed-loop coordinator accept canonical frames. The orchestrator exposes a compatibility projection for existing clients with `frame` containing the complete canonical record plus legacy `eeg_channels`, `sample_rate` and `timestamp` fields. EMG, ECG and EOG rows project to `emg_channels`, `ecg_channels` and `eog_channels`, never to `eeg_channels`. New consumers should use `frame`.

## CLI

Run a checked-in or vendor-supplied suite:

``` bash
fluctara conformance \
  --fixture tests/fixtures/conformance_suite_v1.json \
  --output replay-conformance-receipt.json
```

Use `--json` to print canonical receipt JSON. Exit status is zero only when all lifecycle and pathology findings match the suite. Neither a zero exit nor a receipt authorises hardware qualification, deployment, publication or release.

## Python API

::: fluctara.contracts.conformance

::: fluctara.devices.conformance

::: fluctara.devices.frames
