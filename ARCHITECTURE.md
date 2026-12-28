# Fluctara Architecture

This document covers the backend's internal design. For how the whole system fits together, see
[ECOSYSTEM.md](ECOSYSTEM.md).

## Overview

Rust-first SCPN audio engine with biometric feedback and Python orchestration.

```text
fluctara-rs/              Rust workspace
  crates/
    fluctara-types          Shared types, config, error
    fluctara-physics        UPDE Kuramoto solver, L16 closure, SEC, CGP orbital
    fluctara-consciousness  TCBO/PGBO consciousness metrics
    fluctara-core           Safety kernel, scoring, Bayesian optimizer, predictor
    fluctara-signal         FFT, HRV, EEG, coherence, filters, correlation, voice, EDF+
    fluctara-audio          Binaural, isochronic, noise, spatial, mixer, cymatics
    fluctara-entrainment    Protocol definitions, phase sequencing
    fluctara-evs            Entrainment Verification Score (0-100)
    fluctara-ssgf           Spectral Sampling Gradient Field engine
    fluctara-closedloop     PID, state machine, adaptation, mapper
    fluctara-protocols      PLL, IAF, PAC, HRV coherence protocols
    fluctara-analytics      Correlation, time-lagged analysis, sensor fusion
    fluctara-sc             Stochastic computing (bipolar encoding, chaos generators)
    fluctara-wasm           Browser-side entrainment (wasm-bindgen)
    fluctara-llm            ONNX local LLM, cognitive coach backend
    fluctara-onnx           The one process-wide ONNX Runtime environment shared by the engines
    fluctara-python         PyO3 bridge (all above → Python FFI)

src/fluctara/             Python package
  api/v1/                   REST routers (lazy registry)
  audio/                    Audio synthesis (wraps Rust)
  biometrics/               Biometric ingestion
  clinical/                 Outcomes, FHIR, reports, cognitive battery, terminology
  closedloop/               Closed-loop coordinator
  content/                  Content library, educational
  cosmic/                   Astrology, geometry, CGP
  db/                       SQLAlchemy ORM, Alembic migrations
  devices/                  Device catalogue, BrainFlow/LSL/replay adapters, provider refusals
  entrainment/              Protocol management
  evs/                      EVS orchestration
  intelligence/             Recommender, optimizer, coach, content gen, knowledge
  lazarus/                  Kuramoto healing engine
  middleware/               Security headers, input validation, rate limiting, caching, error recovery
  notifications/            Multi-channel notifications
  personalization/          Engine, research params, questionnaire, SCIP
  platform/                 Auth, membership, onboarding, presets, profile I/O
  privacy/                  GDPR/HIPAA consent, anonymization, audit
  protocols/                Gamma, vagus, HRV, tinnitus, ANS, breath, chronotype, cross-modal, IAF, theta-gamma
  sessions/                 Orchestrator, group sessions
  therapy/                  6 frameworks (CBT/ACT/DBT/MI/MBCT/SF)
  vibrana/                  Sacred geometry entrainment
  visualization/            Visual entrainment, A/V sync
  ws/                       WebSocket routers

docs/site/                Static landing page (GitHub Pages → fluctara.com)
tests/                    Unit, integration, e2e, benchmarks
```

Counts at this revision: <!-- metric:rust_crates -->20<!-- /metric --> Rust crates with <!-- metric:rust_tests -->1,200+<!-- /metric --> Rust test functions; <!-- metric:python_modules -->1,400+<!-- /metric --> Python modules with <!-- metric:python_tests -->18,000+<!-- /metric --> Python test functions; <!-- metric:rest_operations -->2,300+<!-- /metric --> REST operations across <!-- metric:rest_routers -->210+<!-- /metric --> routers; <!-- metric:ws_endpoints -->24<!-- /metric --> WebSocket endpoints across <!-- metric:ws_routers -->14<!-- /metric --> routers (bound to `tools/repo_metrics.py`).

## Data Flow

```text
User Request → FastAPI → Middleware Stack → API Route
                                              ↓
                                    Python Engine (orchestration)
                                              ↓
                                    Rust Crate (computation via PyO3)
                                              ↓
                                    Response (JSON / WebSocket / Audio)
```

## Key Design Decisions

1. **Rust for computation, Python for orchestration** — all signal processing, audio synthesis, physics, and scoring in Rust. Python handles HTTP, WebSocket, DB, and business logic.
2. **Domain-driven layout** — no phase numbering, modules organised by domain.
3. **Graceful degradation** — all Rust features optional (`HAS_RUST` guard). A device without an adapter is refused with its requirement and never replaced by generated data.
4. **ORM + in-memory dual** — each engine has both in-memory (fast, test-friendly) and ORM-backed (persistent) implementations.
5. **OpenAPI from the code** — `fluctara.server` generates the schema. The website and the production host do not serve it.

## Methods and their sources

The publication or practice behind selected methods. "Own design" means that no
external publication describes the method; see [VALIDATION.md](VALIDATION.md) for
what is tested.

| Feature | Module | Reference |
|---------|--------|-----------|
| Heun stochastic integrator (O(dt)) | fluctara-physics/upde.rs | Kloeden & Platen 1992 |
| Welch averaged periodogram | fluctara-signal/fft.rs | Welch 1967 |
| Sample entropy + DFA α | fluctara-signal/hrv.rs | Richman & Moorman 2000, Peng et al. 1995 |
| Chirped binaural beats | fluctara-audio/binaural.rs | Schwarz & Taylor 2005 |
| ISO 226 equal-loudness normalisation | fluctara-audio/mixer.rs | ISO 226:2003 |
| Stochastic resonance injection | fluctara-audio/noise.rs | Benzi et al. 1981, Moss et al. 2004 |
| IAF-relative frequency targeting | personalization/engine.py | Klimesch 1999 |
| Real-time PID frequency controller | closedloop/frequency_controller.py | Own design |
| Sigmoid phase transitions | fluctara-entrainment/phase.rs | Psychoacoustic literature |
| Adverse event tracking | clinical/outcomes.py | Clinical best practice |
| Ultradian BRAC attention cycles | advancedai/engine.py | Kleitman 1982 |
| WebSocket token authentication | ws/auth.py | Security best practice |
| Spectral entropy (consciousness) | fluctara-signal/eeg.rs | Viertio-Oja et al. 2004 |
| Permutation entropy | fluctara-signal/eeg.rs | Bandt & Pompe 2002 |
| 1/f spectral slope | fluctara-signal/eeg.rs | Voytek et al. 2015 |
| Phase-locking value (PLV) | fluctara-signal/coherence.rs | Lachaux et al. 1999 |
| Respiratory sinus arrhythmia | fluctara-signal/hrv.rs | Porges 2007 |
| Multi-type EEG artefact classifier | fluctara-signal/eeg.rs | Clinical EEG practice |
| Heart-brain coherence | fluctara-signal/coherence.rs | Park et al. 2014 |
| Dose-response model (PK) | intelligence/dose_response.py | Own design (Emax analogy) |
| Washout period tracker | intelligence/washout.py | Own design |
| Reproducibility coefficient | intelligence/reproducibility.py | Own design (ICC) |
| Polyvagal state classifier | protocols/polyvagal.py | Porges 2011 |
| Sleep debt accumulator | sleep/engine.py | Borbély two-process |
| Neural efficiency index | intelligence/effectiveness.py | Own design |
| Discovery Engine (5-axis) | intelligence/discovery.py | Own design (cross-domain) |
| Session Context readiness | intelligence/session_context.py | Own design (6-dimensional) |
