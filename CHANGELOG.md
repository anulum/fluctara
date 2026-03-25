# Changelog

All notable changes to Fluctara are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Elite Phase 1A: Alembic migration infrastructure + repository pattern
- Elite Phase 1B: ORM-backed engines (user, privacy, notifications, groups, SCIP)
- Elite Phase 2: 7 Rust performance modules (correlation, voice analysis, EDF+, Bayesian, predictor, cymatics, CGP)
- Elite Phase 3: Test hardening for vibrana, lazarus, therapy, wellnessai, webxr, voiceai (41 new tests)
- ELITE_PLAN.md: 5-phase roadmap for production-grade quality
- PORTING_PLAN.md: 10-batch CCW feature parity plan
- Enterprise repo hardening: ARCHITECTURE.md, CONTRIBUTING.md, SECURITY.md, CONTRIBUTORS.md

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
