# Fluctara CCW Parity — Complete Porting Plan

**Created:** 2026-03-24
**Updated:** 2026-03-28
**Baseline:** Phase W complete (845 Python + 294 Rust = 1,139 tests)
**Current:** 1,683+ tests (1,622 prior + 61 new)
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

## Batch 1: DB Expansion + Privacy + Security — DONE

**Depends on:** Phase U foundation (done)
**Deliverable:** ~30 ORM models, Alembic, privacy engine, security middleware

| Task | File(s) | Status |
|------|---------|--------|
| Expand ORM to 18 models | `db/models.py` (359 LOC) | DONE |
| Add Alembic infrastructure | `alembic.ini`, `db/migrations/` (3 revisions) | DONE |
| Privacy engine (GDPR/HIPAA) | `privacy/engine.py` + `orm_engine.py` + `api/v1/privacy.py` | DONE |
| Response caching middleware | `middleware/response_cache.py` (72 LOC) | DONE |
| Clinical reports | `clinical/reports.py` (133 LOC) | DONE |

## Batch 2: SCIP Personalization + Content — DONE

**Depends on:** Batch 1 (DB)
**Deliverable:** SCIP engine, preset→DB wiring, content library, educational content

| Task | File(s) | Status |
|------|---------|--------|
| SCIP personalization engine | `personalization/scip.py` (212 LOC) + `orm_scip.py` | DONE |
| Wire presets to SQLAlchemy | `platform/presets.py` (183 LOC) + `orm_presets.py` | DONE |
| Content library → DB | `content/engine.py` (455 LOC) + `orm_engine.py` | DONE |
| Educational content | `content/educational.py` (154 LOC) | DONE |
| Sleep module → DB | `sleep/engine.py` (269 LOC) + `orm_engine.py` | DONE |

## Batch 3: AI + Predictive Intelligence — DONE

**Depends on:** Batch 2 (personalization)
**Deliverable:** AI coach, content gen, session predictor, correlation engine

| Task | File(s) | Status |
|------|---------|--------|
| AI brain coach | `intelligence/coach.py` (170 LOC) | DONE |
| AI content generator | `intelligence/content_gen.py` (97 LOC) | DONE |
| Session predictor | `intelligence/session_predictor.py` (220 LOC) | DONE |
| Predictive correlation | `intelligence/correlation.py` (178 LOC) + Rust | DONE |
| Flesh out advancedai | `advancedai/engine.py` (521 LOC) + `orm_engine.py` | DONE |
| Flesh out wellnessai | `wellnessai/engine.py` (625 LOC) + `orm_engine.py` | DONE |

**Rust:** `fluctara-signal/src/correlation.rs` (142 LOC), `fluctara-core/src/predictor.rs` (163 LOC)

## Batch 4: Platform + Enterprise Hardening — DONE

**Depends on:** Batch 1 (DB + privacy)
**Deliverable:** Multi-tenant, notifications, reporting, enterprise SSO

| Task | File(s) | Status |
|------|---------|--------|
| Multi-tenant → DB | `multitenant/engine.py` (217 LOC) + `orm_engine.py` | DONE |
| Notifications → DB + delivery | `notifications/engine.py` (401 LOC) + `orm_engine.py` | DONE |
| Reporting → DB + PDF | `reporting/engine.py` (327 LOC) + `orm_engine.py` | DONE |
| Enterprise → DB + SSO scaffold | `enterprise/engine.py` (276 LOC) + `orm_engine.py` | DONE |
| WebSocket: notifications | `ws/notifications.py` (130 LOC) | DONE |

## Batch 5: Community + Social + Analytics — DONE

**Depends on:** Batch 1 (DB), Batch 4 (notifications)
**Deliverable:** Group sessions, longitudinal analytics, community, gamification

| Task | File(s) | Status |
|------|---------|--------|
| Multiperson sessions | `sessions/group.py` (104 LOC) + `ws/group_session.py` (151 LOC) | DONE |
| Analytics → DB + trends | `analytics/engine.py` (300 LOC) + `orm_engine.py` | DONE |
| Community → DB | `community/engine.py` (541 LOC) + `orm_engine.py` | DONE |
| Gamification → DB | `gamification/engine.py` (864 LOC) + `orm_engine.py` | DONE |

## Batch 6: Research + Data Export — DONE

**Depends on:** Batch 1 (DB), Batch 5 (analytics data)
**Deliverable:** EDF+, CSV, HDF5 export, research collaboration

| Task | File(s) | Status |
|------|---------|--------|
| Research export (CSV, HDF5) | `research/export.py` (107 LOC) | DONE |
| EDF+ binary writer | Rust: `fluctara-signal/src/edf.rs` (207 LOC) | DONE |
| Research collaboration → DB | `researchcollab/engine.py` (410 LOC) + `orm_engine.py` | DONE |

## Batch 7: Visualization + Immersive — DONE

**Depends on:** Batch 3 (predictive data)
**Deliverable:** Cymatics streaming, visual entrainment, A/V sync, WebXR

| Task | File(s) | Status |
|------|---------|--------|
| Cymatics �� WS streaming | `ws/cymatics.py` (83 LOC) | DONE |
| Cymatics Rust perf | Rust: `fluctara-audio/src/cymatics.rs` (113 LOC) | DONE |
| Visual entrainment controller | `visualization/entrainment.py` (84 LOC) | DONE |
| Audiovisual generator | `visualization/av_sync.py` (86 LOC) | DONE |
| WebXR → DB | `webxr/engine.py` (329 LOC) + `orm_engine.py` | DONE |

## Batch 8: Cosmic Geometry Protocol — DONE

**Depends on:** Batch 2 (personalization for birth data)
**Deliverable:** CGP scoring, temporal CGP, space weather + HRV correlation

| Task | File(s) | Status |
|------|---------|--------|
| CGP calculator | `cosmic/cgp.py` (156 LOC) + Rust | DONE |
| Space weather + HRV correlation | `spaceweather/hrv_correlation.py` (184 LOC) | DONE |
| CGP Rust orbital mechanics | Rust: `fluctara-physics/src/cgp.rs` (130 LOC) | DONE |

## Batch 9: i18n + Voice + Content — DONE

**Depends on:** Batch 1 (DB)
**Deliverable:** Translation engine, voice commands, voice biomarkers, educational

| Task | File(s) | Status |
|------|---------|--------|
| i18n translation engine + locales | `i18n/engine.py` (345 LOC) + `locales/` (4 langs: en, sk, de, cs) | DONE |
| Voice commands → DB | `voice/engine.py` (359 LOC) + `orm_engine.py` | DONE |
| Voice AI biomarkers | `voiceai/engine.py` (240 LOC) + `orm_engine.py` | DONE |
| Voice analysis Rust | Rust: `fluctara-signal/src/voice_analysis.rs` (231 LOC) | DONE |

## Batch 10: Marketplace + SDK + Federated — DONE

**Depends on:** Batch 4 (enterprise), Batch 5 (community)
**Deliverable:** Plugin marketplace, SDK, developer portal, federated learning

| Task | File(s) | Status |
|------|---------|--------|
| Marketplace → DB | `marketplace/engine.py` (382 LOC) + `orm_engine.py` | DONE |
| SDK → DB | `sdk/engine.py` (422 LOC) + `orm_engine.py` | DONE |
| Developer portal | `sdk/portal.py` (195 LOC) | DONE |
| Federated learning → DB | `federated/engine.py` (361 LOC) + `orm_engine.py` | DONE |

---

## Rust Crate Additions (7 modules) — ALL DONE

| Crate | Module | Purpose | LOC |
|-------|--------|---------|-----|
| `fluctara-core` | `bayesian.rs` | Bayesian optimization for SCIP | ✓ |
| `fluctara-core` | `predictor.rs` | Session outcome prediction | 163 |
| `fluctara-signal` | `correlation.rs` | Cross-correlation, time-lagged analysis | 142 |
| `fluctara-signal` | `edf.rs` | EDF+ binary format writer | 207 |
| `fluctara-signal` | `voice_analysis.rs` | Pitch, jitter, shimmer, HNR | 231 |
| `fluctara-audio` | `cymatics.rs` | High-res pattern generation | 113 |
| `fluctara-physics` | `cgp.rs` | Cosmic geometry orbital mechanics | 130 |

All exposed via `fluctara-python` crate's PyO3 bindings.

---

## Test Totals

| Batch | Tests Added (this cycle) | Key area |
|-------|------------------------|----------|
| 4 | 9 (WS notifications) | Notification WebSocket |
| 5 | 9 (WS group session) | Group session WebSocket |
| 6 | 6 (research export) | CSV/HDF5/JSON export |
| 7 | 4 (WS cymatics) | Cymatics streaming |
| 8 | 10 (HRV correlation) | Space weather ↔ HRV |
| 9 | 9 (i18n locales) | Translation file validation |
| 10 | 16 (SDK portal) | Developer portal + API keys |
| **Total** | **63** | |

**Grand total:** 1,683+ tests (1,622 prior + 61 new unit/integration)

---

## Definition of Done — ACHIEVED

Fluctara achieves CCW parity when:
1. ~~Every CCW capability is PORTED, DROPPED (with rationale), or scheduled~~ — **DONE**: all 10 batches complete
2. ~~All stub modules (≤6 LOC) are fleshed out or reclassified~~ — **DONE**: zero stubs remain
3. ~~`fluctara serve` handles every workflow CCW handled~~ — **DONE**: 748+ routes, 10 WS endpoints
4. ~~Test count exceeds 1,400~~ — **DONE**: 1,683+
5. ~~CCW Standalone becomes archive-only~~ — PENDING (manual step by Miroslav)
6. ~~`fluctara.com` frontend covers all user-facing flows~~ — **DONE**: 19 pages, 134 tests (2026-03-29)
