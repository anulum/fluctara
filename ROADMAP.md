# Roadmap

> Last updated: 2026-07-17 (v0.1.0). Codebase counts regenerated with
> `python tools/repo_metrics.py`.

## v0.1.0 — Foundation ✓

- 16-layer SCPN physics engine (Rust)
- 16 Rust crates (152 modules, 610 tests): audio, physics, signal, EVS, SSGF, consciousness, closed-loop, protocols, analytics, stochastic computing, WASM, LLM
- FastAPI server: 175 REST routers (2,083 operations), 15 WebSocket routers (25 endpoints)
- 30 device integrations (EEG, HRV, fNIRS, CGM, wearables, biofeedback, haptics)
- Clinical outcome tracking (PHQ-9, GAD-7, ISI, FHIR R4)
- 10,276 tests (9,666 Python + 610 Rust test functions), 90% coverage gate
- Sphinx documentation (55 pages)
- GitHub Pages deploy with OpenAPI spec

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
  token-scoped profile import and user-path isolation

## v0.2.0 — Planned

- ONNX local LLM integration (beyond stub) and NLI hallucination scoring
- Performance benchmarks for all Rust crates
- MkDocs migration (ecosystem consistency)
- Observability: OpenTelemetry traces, Prometheus metrics, error sink
- Transactional email on production

## v0.3.0 — Planned

- Production PostgreSQL support
- Horizontal scaling for WebSocket streams (Redis backplane)
- Mobile SDK
- FHIR R4 interoperability testing

---

© 1996–2026 Miroslav Šotek. All rights reserved.
