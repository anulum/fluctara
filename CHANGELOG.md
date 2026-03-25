# Changelog

All notable changes to Fluctara are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Elite Phase 1A: Alembic migration infrastructure + repository pattern
- Elite Phase 1B: ORM-backed engines (user, privacy, notifications, groups, SCIP)
- Elite Phase 1C: GenericStore model + PersistentEngineMixin — all 36 in-memory engines now have ORM-backed alternatives (5 batches: analytics/content/sleep/predictive/protocols, community/gamification/marketplace/collab, clinical, enterprise, remaining 15)
- Elite Phase 2: 7 Rust performance modules (correlation, voice analysis, EDF+, Bayesian, predictor, cymatics, CGP)
- Elite Phase 3: Test hardening — 1,217 Python tests + 347 Rust = 1,564 total
  - SpaceWeatherEngine (13 tests), alerts (8), HRV correlation (4)
  - CircuitBreaker (8), RetryPolicy (3), FallbackRegistry (3)
  - 6 integration lifecycle tests (session, sleep→wellness, therapy→report, group, predictive, user isolation)
- Phase 5A: CI coverage gate raised to 75%, pre-commit hooks (ruff)
- Phase 5B: Dockerfile with non-root user, HEALTHCHECK, /health with DB subsystem check
- Phase 5C: Enterprise repo hardening (ARCHITECTURE, CONTRIBUTING, SECURITY, GOVERNANCE, SUPPORT, CONTRIBUTORS, CITATION.cff, Makefile, .github templates)
- API route wiring: 38/44 routes migrated from in-memory _lazy() to Depends(get_db) + ORM engines
  - Batch 1: analytics, content, sleep, predictive, protocols (extended with business logic)
  - Batch 2: community, gamification, marketplace, collab
  - Batch 3: clinical cert/validation, data collection, reporting, research
  - Batch 4: enterprise, federated, multitenant, sdk
  - Batch 5: remaining 15 modules + special routes (notifications, privacy, personalization)
- OpenAPI docs auto-published via GitHub Pages (openapi.json generated on push)
- Server startup benchmark: create_app() ~2.7s for 748 routes
- ELITE_PLAN.md: 5-phase roadmap (9/10 elite criteria met, only frontend pending)
- PORTING_PLAN.md: 10-batch CCW feature parity plan

## [0.1.0] — 2026-03-24

### Added
- Full CCW Standalone feature parity (all 10 porting batches)
- 11 Rust crates (347 tests): types, physics, consciousness, core, ssgf, audio, signal, closedloop, entrainment, evs, python
- 60+ Python domain modules (~1,041 tests) covering audio, biometrics, clinical, devices, entrainment, EVS, intelligence, personalization, protocols, therapy, and more
- 748 API routes across 67+ endpoint groups
- 16 SQLAlchemy ORM models with Alembic migrations
- Privacy engine (GDPR/HIPAA), personalization engine, SCIP adaptive protocol
- 10 evidence-based research presets, questionnaire system, cognitive battery
- Medical terminology (LOINC, ICD-10, CPT), clinical reports
- AI brain coach, content generator, knowledge base
- CGP scoring, space weather alerts, error recovery
- Visual entrainment, audiovisual sync, CGM reports, educational content
- Group sessions, 30+ device integrations
- CI: Python 3.11/3.12/3.13, Rust, mypy, pip-audit, cargo-audit
- Static landing page at fluctara.com via GitHub Pages
