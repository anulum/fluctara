<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Native signal contracts
-->

# Rust Workspace

The Rust workspace at `fluctara-rs/` contains <!-- metric:rust_crates -->20<!-- /metric --> crates that handle all numerical computation. The workspace uses Rust 2024 edition with release-profile LTO, single codegen unit, and stripped binaries for minimal deployment size.

Shared dependencies: `libm`, `num-complex`, `rand`, `serde`, `serde_json`, `thiserror`, `pyo3`, `criterion`.

## Crate Map

| Crate                    | Purpose                                                                                                                                                                                                                                                                                                                                           |
|--------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `fluctara-types`         | Shared types, error definitions, and configuration structs that cross the boundary to Python. Owns frame, capability, qualification, delivery, evidence-graph, adapter replay-conformance, device-bench, privacy-sovereign edge-runtime and smartwatch edge-sync wire contracts.                                                                                         |
| `fluctara-core`          | Scoring engine, token gating, and safety kernel.                                                                                                                                                                                                                    |
| `fluctara-physics`       | Experimental coupled-phase models: UPDE Heun/legacy Euler stepping, L16 PI/history closure, SEC candidate functional, healing-model factors and legacy CGP helpers. See [Native physics contracts](physics-contracts.md) and [SCPN — Self-Consistent Phenomenological Network](../theory/scpn.md).                                                                                                                                                                                                         |
| `fluctara-signal`        | Signal processing: first-window EEG FFT summaries, separate Welch density, persistent filters, HRV composites, descriptive correlations, voice features and EDF bytes. See [Native signal contracts](signal-contracts.md).                                                                                                                                                                       |
| `fluctara-audio`         | Audio synthesis: binaural beat generation, isochronic tone modulation with raised cosine edges, 5-colour noise generators, analytic spatial gains and delays, and bounded phase-continuous sinusoidal sonification rendering. See [Native audio contracts](audio-contracts.md), [Audio Synthesis](../theory/audio-synthesis.md) and [COSMIC Sonification Compiler](../api/cosmic-sonification.md).                                                                            |
| `fluctara-entrainment`   | Standard-library-only catalogue and caller-driven phase sequencing with frequency interpolation. See [Native entrainment contracts](entrainment-contracts.md).                                                                                                                                                                                            |
| `fluctara-evs`           | Entrainment Verification Score: real-time composite EEG-audio correlation scoring (0–100), baseline calibration, session grading (A–F). See [EVS — Entrainment Verification Score](../theory/evs.md).                                                                                                                                                                                  |
| `fluctara-ssgf`          | Spectral Sampling Gradient Field: decoder (gram-softplus / RBF), micro-cycle engine, spectral bridge (Jacobi eigensolver), 8-term cost function, 10-step outer orchestrator. See [Native SSGF contracts](ssgf-contracts.md) and [SSGF — Spectral Sampling Gradient Field](../theory/ssgf.md).                                                                                                                                             |
| `fluctara-consciousness` | Consciousness gating: TCBO (topological boundary via persistent homology / H1 cycles), PGBO (phase→geometry bridge operator). See [Consciousness Gates — TCBO & PGBO](../theory/consciousness-gates.md).                                                                                                                                                                                            |
| `fluctara-closedloop`    | Closed-loop controller: biometric→audio feedback pipeline, PID controllers with anti-windup, prediction model, session state machine (calibration → active → cooldown).                                                                                                                                                                           |
| `fluctara-sc`            | Stochastic computing engine: bipolar encoding, chaos-modulated generators, ultra-dense SCPN computation.                                                                                                                                                                                                                                          |
| `fluctara-wasm`          | WebAssembly bindings via `wasm-bindgen`: main-thread browser synthesis, calibration loopback qualification, Kuramoto twins, artefact conditioning, and partitioned-FFT convolution.                                                                                                                                                 |
| `fluctara-worklet-wasm`  | Minimal `< 120 KB`, zero-import AudioWorklet WebAssembly bindings exporting the `closedloop_worklet_*` numeric ABI for real-time closed-loop rendering inside `AudioWorkletGlobalScope`.                                                                                                                                          |
| `fluctara-llm`           | Generative AI integration: ONNX local LLM runtime, cognitive coach backend, tokenisation helpers.                                                                                                                                                                                                                                                 |
| `fluctara-onnx`          | The one process-wide ONNX Runtime environment. `ort` allows one environment per process and has no public accessor for it, so the audio and LLM engines build every session on the environment this crate creates once. On x86-64 the shared accessor checks for AVX2 before entering the runtime and caches a refusal on unsupported hosts. Audio reports the model as unavailable, the language facade uses its fallback and configured biosignal sessions return an error. |
| `fluctara-dsp-core`      | Allocation-free `no_std` DSP kernels shared by the audio, signal, physics, closed-loop and browser crates. |
| `fluctara-protocols`     | Protocol computation: phase-locked loop, breath analysis, individual alpha frequency detection and phase-amplitude coupling. |
| `fluctara-analytics`     | Deterministic analytics: correlation, distributions, differential-privacy helpers, federated aggregation, sensor fusion, temporal summaries and wellness scores. |
| `fluctara-host-core`     | Native host core for desktop and mobile: a versioned C99 ABI and UniFFI bindings for Swift, Kotlin and Python. See [Native Host Core](../api/closedloop.md#native-host-core-fluctara-host-core). |
| `fluctara-python`        | PyO3 bindings: exposes selected crate functions to Python via `maturin`. A narrow top-level initializer delegates registration to cohesive engine, physics, audio, signal/control, protocol, intelligence, scientific/analytics, and sonification modules. This is the only crate with I/O — it handles the Python ↔ Rust serialisation boundary. |

## Dependency Graph

Each crate and the crates of this workspace that it uses directly:

```text
fluctara-analytics     -> fluctara-dsp-core
fluctara-audio         -> fluctara-dsp-core, fluctara-onnx
fluctara-closedloop    -> fluctara-dsp-core, fluctara-physics, fluctara-signal
fluctara-consciousness -> (none)
fluctara-core          -> fluctara-types
fluctara-dsp-core      -> (none)
fluctara-entrainment   -> (none)
fluctara-evs           -> fluctara-signal
fluctara-host-core     -> fluctara-audio, fluctara-closedloop, fluctara-signal
fluctara-llm           -> fluctara-onnx
fluctara-onnx          -> (none)
fluctara-physics       -> fluctara-dsp-core
fluctara-protocols     -> fluctara-signal
fluctara-python        -> fluctara-analytics, fluctara-audio,
                          fluctara-closedloop, fluctara-consciousness,
                          fluctara-core, fluctara-entrainment, fluctara-evs,
                          fluctara-llm, fluctara-onnx, fluctara-physics,
                          fluctara-protocols, fluctara-sc, fluctara-signal,
                          fluctara-ssgf, fluctara-types
fluctara-sc            -> (none)
fluctara-signal        -> fluctara-dsp-core, fluctara-types
fluctara-ssgf          -> fluctara-consciousness, fluctara-physics
fluctara-types         -> (none)
fluctara-wasm          -> fluctara-audio, fluctara-closedloop,
                          fluctara-dsp-core, fluctara-physics, fluctara-signal
fluctara-worklet-wasm  -> fluctara-audio, fluctara-closedloop, fluctara-signal
```

`fluctara-types` holds the records that Rust and Python exchange; `fluctara-entrainment` defines its own catalogue types without runtime dependencies. The `conformance` module validates replay-only suites and hash-bound receipts against the shared Python fixture; it cannot promote replay evidence into hardware qualification. The `device_bench` module validates session captures, bench records and unit inventory entries against the shared Python fixtures, reproducing their digests; it re-derives every check outcome and verdict and refuses a synthetic capture that claims a pass. The `edge_sync` module validates the official-source platform matrix, versioned edge-node replay suites and hash-bound receipts against the shared Python fixture. It keeps exact-device qualification false. The `edge_runtime` module owns monotonic package-update, selective-disclosure batch and exact acknowledgement records. It validates closed schemas, identifiers, bounds, ordering and canonical SHA-256 identities. Encryption, platform attestation verification and I/O remain in the approved edge client; Rust contract validity cannot authorise physical output or widen data purpose. The `fluctara-python` crate aggregates the entire workspace for the Python bridge. The `fluctara-wasm` crate provides browser-side bindings via `wasm-bindgen`.

## Building

The Rust extension is built with `maturin`:

``` bash
# Development build (debug, faster compile)
maturin develop

# Release build (LTO, optimised)
maturin develop --release

# Build wheel for distribution
maturin build --release
```

The resulting Python extension module is importable as `fluctara_engine` (or via the Python facade modules that wrap it). Its Python-visible export inventory is frozen by the native parity test so domain ownership changes cannot silently remove or add symbols.

## Testing

``` bash
# Run all Rust tests
cd fluctara-rs && cargo test

# Run benchmarks
cd fluctara-rs && cargo bench
```

Benchmarks use `criterion` with configurable sample sizes and warm-up periods. Key benchmarks:

- UPDE integrator throughput (phases/second)
- Audio synthesis latency (samples/second)
- EVS scoring throughput (snapshots/second)
- SSGF outer-cycle wall time
