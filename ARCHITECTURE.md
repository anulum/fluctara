# Fluctara Architecture

## Overview

Rust-first audio entrainment engine with Python orchestration layer.

```
fluctara-rs/              Rust workspace (11 crates, 347 tests)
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
    fluctara-python         PyO3 bridge (all above → Python FFI)

src/fluctara/             Python package (60+ modules, ~1,000 tests)
  api/v1/                   748 REST endpoints
  audio/                    Audio synthesis (wraps Rust)
  biometrics/               Biometric ingestion
  clinical/                 Outcomes, FHIR, reports, cognitive battery, terminology
  closedloop/               Closed-loop coordinator
  content/                  Content library, educational
  cosmic/                   Astrology, geometry, CGP
  db/                       SQLAlchemy ORM (16 models), Alembic migrations
  devices/                  30+ device adapters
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
  ws/                       7 WebSocket endpoints

docs/site/                Static landing page (GitHub Pages → fluctara.com)
tests/                    Unit, integration, e2e, benchmarks
```

## Data Flow

```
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
2. **Domain-driven layout** — no phase numbering, modules organized by domain.
3. **Graceful degradation** — all Rust features optional (`HAS_RUST` guard). All device integrations degrade when hardware absent.
4. **ORM + in-memory dual** — each engine has both in-memory (fast, test-friendly) and ORM-backed (persistent) implementations.
5. **OpenAPI auto-published** — `openapi.json` generated on each push to main, available at `fluctara.com/openapi.json`.

## Unprecedented Features (2026-03-29)

Features present in Fluctara that exist in no competing consumer entrainment product:

| Feature | Module | Reference |
|---------|--------|-----------|
| Heun stochastic integrator (O(dt)) | fluctara-physics/upde.rs | Kloeden & Platen 1992 |
| Welch averaged periodogram | fluctara-signal/fft.rs | Welch 1967 |
| Sample entropy + DFA α | fluctara-signal/hrv.rs | Richman & Moorman 2000, Peng et al. 1995 |
| Chirped binaural beats | fluctara-audio/binaural.rs | Schwarz & Taylor 2005 |
| ISO 226 equal-loudness normalisation | fluctara-audio/mixer.rs | ISO 226:2003 |
| Stochastic resonance injection | fluctara-audio/noise.rs | Benzi et al. 1981, Moss et al. 2004 |
| IAF-relative frequency targeting | personalization/engine.py | Klimesch 1999 |
| Real-time PID frequency controller | closedloop/frequency_controller.py | Novel |
| Sigmoid phase transitions | fluctara-entrainment/phase.rs | Psychoacoustic literature |
| Adverse event tracking | clinical/outcomes.py | Clinical best practice |
| Ultradian BRAC attention cycles | advancedai/engine.py | Kleitman 1982 |
| WebSocket token authentication | ws/auth.py | Security best practice |
