# Fluctara CCW Parity — Complete Porting Plan

**Created:** 2026-03-24
**Baseline:** Phase W complete (845 Python + 294 Rust = 1,139 tests)
**Goal:** 100% CCW Standalone feature parity

---

## Architecture Note

Most "stub" modules already have 150-450 LOC of working in-memory logic with full
dataclass models, enums, and API routes. The upgrade path for each is:
1. Wire to SQLAlchemy DB (replace `dict[str, Dataclass]` storage)
2. Add missing CCW-specific domain logic
3. Add tests
4. Move compute-heavy algorithms to Rust where beneficial

---

## Batch 1: DB Expansion + Privacy + Security

**Depends on:** Phase U foundation (done)
**Deliverable:** ~30 ORM models, Alembic, privacy engine, security middleware

| Task | File(s) | Status |
|------|---------|--------|
| Expand ORM to ~30 models | `db/models.py` | TODO |
| Add Alembic infrastructure | `alembic.ini`, `db/migrations/` | TODO |
| Privacy engine (GDPR/HIPAA) | `privacy/engine.py`, `api/v1/privacy.py` | NEW |
| Response caching middleware | `middleware/response_cache.py` | NEW |
| Clinical reports PDF | `clinical/reports.py` | NEW |

## Batch 2: SCIP Personalization + Content

**Depends on:** Batch 1 (DB)
**Deliverable:** SCIP engine, preset→DB wiring, content library, educational content

| Task | File(s) | Status |
|------|---------|--------|
| SCIP personalization engine | `personalization/scip.py` | NEW |
| Wire presets to SQLAlchemy | `platform/presets.py` update | UPGRADE |
| Content library → DB | `content/engine.py` upgrade | UPGRADE |
| Educational content | `content/educational.py` | NEW |
| Sleep module → DB | `sleep/engine.py` upgrade | UPGRADE |

## Batch 3: AI + Predictive Intelligence

**Depends on:** Batch 2 (personalization)
**Deliverable:** AI coach, content gen, session predictor, correlation engine

| Task | File(s) | Status |
|------|---------|--------|
| AI brain coach | `intelligence/coach.py` | NEW |
| AI content generator | `intelligence/content_gen.py` | NEW |
| Session predictor | `predictive/session_predictor.py` | NEW |
| Predictive correlation | `predictive/correlation.py` + Rust | NEW |
| Flesh out advancedai | `advancedai/engine.py` upgrade | UPGRADE |
| Flesh out wellnessai | `wellnessai/engine.py` upgrade | UPGRADE |

**Rust additions:** `fluctara-signal/src/correlation.rs`, `fluctara-core/src/predictor.rs`

## Batch 4: Platform + Enterprise Hardening

**Depends on:** Batch 1 (DB + privacy)
**Deliverable:** Multi-tenant, notifications, reporting, enterprise SSO

| Task | File(s) | Status |
|------|---------|--------|
| Multi-tenant → DB | `multitenant/engine.py` upgrade | UPGRADE |
| Notifications → DB + delivery | `notifications/engine.py` upgrade | UPGRADE |
| Reporting → DB + PDF | `reporting/engine.py` upgrade | UPGRADE |
| Enterprise → DB + SSO scaffold | `enterprise/engine.py` upgrade | UPGRADE |
| WebSocket: notifications | `ws/notifications.py` | NEW |

## Batch 5: Community + Social + Analytics

**Depends on:** Batch 1 (DB), Batch 4 (notifications)
**Deliverable:** Group sessions, longitudinal analytics, community, gamification

| Task | File(s) | Status |
|------|---------|--------|
| Multiperson sessions | `sessions/group.py`, `ws/group_session.py` | NEW |
| Analytics → DB + trends | `analytics/engine.py` upgrade | UPGRADE |
| Community → DB | `community/engine.py` upgrade | UPGRADE |
| Gamification → DB | `gamification/engine.py` upgrade | UPGRADE |

## Batch 6: Research + Data Export

**Depends on:** Batch 1 (DB), Batch 5 (analytics data)
**Deliverable:** EDF+, CSV, HDF5 export, research collaboration

| Task | File(s) | Status |
|------|---------|--------|
| Research export (CSV, HDF5) | `research/export.py` | NEW |
| EDF+ binary writer | Rust: `fluctara-signal/src/edf.rs` | NEW |
| Research collaboration → DB | `researchcollab/engine.py` upgrade | UPGRADE |

## Batch 7: Visualization + Immersive

**Depends on:** Batch 3 (predictive data)
**Deliverable:** Cymatics streaming, visual entrainment, A/V sync, WebXR

| Task | File(s) | Status |
|------|---------|--------|
| Cymatics → WS streaming | `ws/cymatics.py` | NEW |
| Cymatics Rust perf | Rust: `fluctara-audio/src/cymatics.rs` | NEW |
| Visual entrainment controller | `visualization/entrainment.py` | NEW |
| Audiovisual generator | `visualization/av_sync.py` | NEW |
| WebXR → DB | `webxr/engine.py` upgrade | UPGRADE |

## Batch 8: Cosmic Geometry Protocol

**Depends on:** Batch 2 (personalization for birth data)
**Deliverable:** CGP scoring, temporal CGP, space weather + HRV correlation

| Task | File(s) | Status |
|------|---------|--------|
| CGP calculator | `cosmic/cgp.py` + Rust | NEW |
| Space weather + HRV correlation | `spaceweather/hrv_correlation.py` | NEW |
| CGP Rust orbital mechanics | Rust: `fluctara-physics/src/cgp.rs` | NEW |

## Batch 9: i18n + Voice + Content

**Depends on:** Batch 1 (DB)
**Deliverable:** Translation engine, voice commands, voice biomarkers, educational

| Task | File(s) | Status |
|------|---------|--------|
| i18n translation engine | `i18n/engine.py` upgrade + locales/ | UPGRADE |
| Voice commands → DB | `voice/engine.py` upgrade | UPGRADE |
| Voice AI biomarkers | `voiceai/engine.py` upgrade + Rust | UPGRADE |
| Voice analysis Rust | Rust: `fluctara-signal/src/voice_analysis.rs` | NEW |

## Batch 10: Marketplace + SDK + Federated

**Depends on:** Batch 4 (enterprise), Batch 5 (community)
**Deliverable:** Plugin marketplace, SDK, developer portal, federated learning

| Task | File(s) | Status |
|------|---------|--------|
| Marketplace → DB | `marketplace/engine.py` upgrade | UPGRADE |
| SDK → DB | `sdk/engine.py` upgrade | UPGRADE |
| Developer portal | `sdk/portal.py` | NEW |
| Federated learning → DB | `federated/engine.py` upgrade | UPGRADE |

---

## Rust Crate Additions (7 new modules)

| Crate | Module | Purpose |
|-------|--------|---------|
| `fluctara-core` | `bayesian.rs` | Bayesian optimization for SCIP |
| `fluctara-core` | `predictor.rs` | Session outcome prediction |
| `fluctara-signal` | `correlation.rs` | Cross-correlation, time-lagged analysis |
| `fluctara-signal` | `edf.rs` | EDF+ binary format writer |
| `fluctara-signal` | `voice_analysis.rs` | Pitch, jitter, shimmer, HNR |
| `fluctara-audio` | `cymatics.rs` | High-res pattern generation |
| `fluctara-physics` | `cgp.rs` | Cosmic geometry orbital mechanics |

All exposed via `fluctara-python` crate's PyO3 bindings.

---

## Estimated Totals

| Batch | Python files | Rust files | Tests | Key area |
|-------|-------------|-----------|-------|----------|
| 1 | ~20 | 0 | ~60 | DB + privacy + security |
| 2 | ~15 | 0 | ~45 | SCIP + presets + content |
| 3 | ~15 | 2 | ~40 | AI + predictive |
| 4 | ~18 | 0 | ~45 | Enterprise |
| 5 | ~12 | 0 | ~35 | Community + analytics |
| 6 | ~10 | 1 | ~30 | Research export |
| 7 | ~10 | 1 | ~25 | Visualization |
| 8 | ~8 | 1 | ~25 | Cosmic geometry |
| 9 | ~12 | 1 | ~30 | i18n + voice |
| 10 | ~12 | 0 | ~25 | Marketplace + SDK |
| **Total** | **~132** | **7** | **~360** | |

**Post-completion target:** ~1,500 tests, ~30 ORM models, 100% CCW parity.

---

## Definition of Done

Fluctara achieves CCW parity when:
1. Every CCW capability is PORTED, DROPPED (with rationale), or scheduled
2. All stub modules (≤6 LOC) are fleshed out or reclassified
3. `fluctara serve` handles every workflow CCW handled
4. Test count exceeds 1,400
5. CCW Standalone becomes archive-only
