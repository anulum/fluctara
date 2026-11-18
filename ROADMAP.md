# Roadmap

> Last updated: 2026-11-18. Milestones list what each release delivered; current codebase counts are in
> the README status line, bound to `python tools/repo_metrics.py`.

## v0.1.0 — Foundation ✓

- 16-layer SCPN physics engine (Rust)
- Rust workspace: audio, physics, signal, EVS, SSGF, consciousness, closed-loop, protocols, analytics, stochastic computing, WASM, LLM
- FastAPI server with versioned REST and WebSocket routers
- Device catalogue of 30 types with BrainFlow, LSL and replay adapters (per-device integration status added 2026-09-15; four types connect locally, unqualified)
- Clinical outcome tracking (PHQ-9, GAD-7, ISI, FHIR R4)
- Python and Rust test suites behind a CI coverage gate
- Sphinx documentation
- OpenAPI contract generation (public Pages/spec publication held until launch)

## Delivered since the April snapshot (2026-04 → 2026-07)

- Database-backed persistence for the 16 formerly in-memory module stores —
  WebXR and Federated included, which closes the first v0.2.0 item early —
  plus session-scoped persistence for the adaptive-protocol and coach hot paths
  (54 persistent stores over 20 mapped tables)
- Exact Vietoris–Rips persistent homology, empirical IIT Φ, IIR HF-HRV
  extraction, full YIN/pYIN pitch detection, corrected Box–Muller sampling
- True Laplace and Gaussian differential-privacy mechanisms
- Live NOAA SWPC space-weather feed (opt-in, cached, labelled data source,
  simulator fallback — never fabricates a reading)
- Hardening: bandit medium+ CI gate, hash-locked CI dependency installs,
  token-scoped profile import and user-path isolation; password reset atomically
  revokes pending passkey-registration ceremonies

## v0.2.0 — Current

Delivered:

- Observability: OpenTelemetry traces, Prometheus metrics, and a Sentry-compatible error sink
- Production transactional email
- Production PostgreSQL support for the ORM layer
- Redis-backed cross-worker WebSocket fan-out
- Embeddable biometric-regulation SDK with raw-EEG stream observation
- Performance benchmarks for every Rust crate that can carry one — 13 of 16.
  The WebAssembly and Python binding crates are `cdylib` only, so a Criterion
  benchmark cannot link against them, and the work they marshal lives in crates
  that are benchmarked; the ONNX crate has no inference to measure until the
  integration below lands. Coverage and results are recorded under
  `docs/manual/benchmarks/`, which the documentation build renders.

Remaining:

- ONNX local LLM integration (beyond stub) and NLI hallucination scoring
- MkDocs migration (ecosystem consistency) — the manual is converted, builds
  under `mkdocs build --strict` and is gated in CI; the reStructuredText tree it
  came from is retained until the conversion is accepted, and goes with that
- Auth hardening: browser passkey portal controls and OpenBao key storage
  (server-side WebAuthn registration/passwordless/second-factor ceremonies implemented)

## v0.3.0 — Planned

- TimescaleDB support for biometric time-series
- Native iOS/Android SDK and client
- FHIR R4 interoperability testing

---

© 1996–2026 Miroslav Šotek. All rights reserved.
