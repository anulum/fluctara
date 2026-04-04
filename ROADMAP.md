# Roadmap

> Last updated: 2026-04-04 (v0.1.0).

## v0.1.0 — Foundation ✓

- 16-layer SCPN physics engine (Rust)
- 16 Rust crates: audio, physics, signal, EVS, SSGF, consciousness, closed-loop, protocols, analytics, stochastic computing, WASM, LLM
- FastAPI server: 74 REST routers, 14 WebSocket routers
- 30+ device integrations (EEG, HRV, fNIRS, CGM)
- Clinical outcome tracking (PHQ-9, GAD-7, ISI, FHIR R4)
- 4,952 tests (4,540 Python + 412 Rust), 90% coverage gate
- Sphinx documentation (54 pages)
- GitHub Pages deploy with OpenAPI spec

## v0.2.0 — Planned

- Database-backed WebXR and Federated modules (currently in-memory)
- ONNX local LLM integration (beyond stub)
- Performance benchmarks for all Rust crates
- MkDocs migration (ecosystem consistency)

## v0.3.0 — Planned

- Production PostgreSQL support
- Horizontal scaling for WebSocket streams
- Mobile SDK
- FHIR R4 interoperability testing

---

© 1996–2026 Miroslav Šotek. All rights reserved.
