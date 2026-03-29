# Fluctara Roadmap

**Created:** 2026-03-24
**Baseline:** Phase T complete, 322 tests passing (pytest), 304 Rust tests
**Goal:** Full feature parity with CCW Standalone, then Fluctara-only evolution

---

## Gap Analysis: CCW Standalone → Fluctara

### Legend

- **PORTED** — Implemented in Fluctara (Rust + Python), tested, working
- **PARTIAL** — Module exists with real code but missing CCW capabilities
- **STUB** — Package exists with ≤6 LOC, API routes scaffolded, no real logic
- **MISSING** — Not in Fluctara at all (no module, no stub)

### Core Engine (PORTED — complete)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| backfire-kernel (6 crates) | fluctara-rs (11 crates) | PORTED — superset |
| SCPN live bridge | scpn/ (5 files, 438 LOC) | PORTED |
| SSGF bridge | ssgf via Rust + Python | PORTED |
| Audio generation | audio/ + fluctara-audio crate | PORTED |
| Signal processing | fluctara-signal crate | PORTED |
| Closed-loop control | closedloop/ + fluctara-closedloop | PORTED |
| EVS engine | evs/ + fluctara-evs crate | PORTED |
| Entrainment protocols | entrainment/ + fluctara-entrainment | PORTED |
| Consciousness metrics | fluctara-consciousness crate | PORTED |
| Session persistence | db/sessions.py (SQLite) | PORTED |
| Session orchestrator | sessions/orchestrator.py | PORTED |
| Configuration | config.py (env vars) | PORTED |

### Biometric Devices (PORTED — 30+ devices)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| Apple Watch HRV | devices/wearables/apple_watch.py | PORTED |
| Garmin Connect | devices/wearables/garmin.py | PORTED |
| Fitbit | devices/wearables/fitbit.py | PORTED |
| Oura Ring | devices/wearables/oura.py | PORTED |
| WHOOP | devices/wearables/whoop.py | PORTED |
| Polar | devices/wearables/polar.py | PORTED |
| Withings | devices/wearables/withings.py | PORTED |
| Samsung Health | devices/wearables/samsung.py | PORTED |
| Huawei Health | devices/wearables/huawei.py | PORTED |
| Eight Sleep | devices/wearables/eightsleep.py | PORTED |
| Terra unified API | devices/wearables/terra.py | PORTED |
| BrainFlow bridge | devices/neuro/brainflow_adapter.py | PORTED |
| Emotiv | devices/neuro/emotiv.py | PORTED |
| FocusCalm | devices/neuro/focuscalm.py | PORTED |
| Mendi fNIRS | devices/neuro/mendi.py | PORTED |
| Apollo Neuro | devices/biofeedback/apollo_neuro.py | PORTED |
| EmotiBit | devices/biofeedback/emotibit.py | PORTED |
| HeartMath | devices/biofeedback/heartmath.py | PORTED |
| LIEF | devices/biofeedback/lief.py | PORTED |
| Spire | devices/biofeedback/spire.py | PORTED |
| Dexcom CGM | devices/metabolic/dexcom.py | PORTED |
| Freestyle Libre | devices/metabolic/freestyle_libre.py | PORTED |
| BLE transport | devices/ble_transport.py | PORTED |
| Device manager | devices/manager.py | PORTED |
| Device catalog | devices/catalog.py | PORTED |
| Muse EEG | — | MISSING (BrainFlow covers it) |
| OpenBCI | — | MISSING (BrainFlow covers it) |
| Neurosity Crown | — | MISSING |

### Clinical & Medical (PARTIAL)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| Clinical outcomes (PHQ-9, GAD-7, ISI) | clinical/outcomes.py | PORTED |
| FHIR R4 export | clinical/fhir.py | PORTED |
| Clinical certification | clinicalcert/ (209 LOC) | PARTIAL |
| Clinical validation framework | clinicalvalidation/ (330 LOC) | PARTIAL |
| Clinical reports (PDF) | — | MISSING |
| Document processor (OCR/NLP) | — | MISSING |
| Terminology service (SNOMED, ICD-10) | — | MISSING |
| Population analytics | — | MISSING |

### AI & Intelligence (PARTIAL)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| Recommender | intelligence/recommender.py | PORTED |
| Effectiveness scoring | intelligence/effectiveness.py | PORTED |
| Session monitor | intelligence/monitor.py | PORTED |
| Optimizer | intelligence/optimizer.py | PORTED |
| Advanced AI engine | advancedai/ (160 LOC) | PARTIAL |
| Wellness AI | wellnessai/ (244 LOC) | PARTIAL |
| AI brain coach | — | MISSING |
| AI content generator | — | MISSING |
| AI therapeutic engine | — | MISSING |
| AI protocol optimizer (Bayesian) | — | MISSING |
| AI session predictor (ML) | — | MISSING |
| Predictive correlation engine | — | MISSING |
| Predictive wellness AI | — | MISSING |
| RAG knowledge API | — | MISSING |

### Specialized Protocols (PARTIAL)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| 6 core entrainment protocols | protocols/ (283 LOC) | PORTED |
| ANS targeting | protocols/ans.py | PORTED |
| Breath pacer | protocols/breath_pacer.py | PORTED |
| Chronotype optimizer | protocols/chronotype.py | PORTED |
| Cross-modal sync | protocols/cross_modal.py | PORTED |
| IAF calibration | protocols/iaf.py | PORTED |
| Theta-gamma coupling | protocols/theta_gamma.py | PORTED |
| GENUS protocol + cognitive battery | — | MISSING |
| 40Hz gamma clinical protocol | — | MISSING |
| Gamma clinical protocol | — | MISSING |
| VIBRANA engine + bridge | vibrana/ (119 LOC) | PARTIAL |
| Lazarus recovery engine | lazarus/ (119 LOC) | PARTIAL |
| Adaptive protocol engine | — | MISSING |

### Personalization & Profiles (MISSING most)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| User profiles (birth, biometrics) | — | MISSING |
| SCIP personalization engine (55KB) | — | MISSING |
| Personalization engine | — | MISSING |
| Parameter optimization (Bayesian) | — | MISSING |
| Preset manager (user CRUD) | — | MISSING |
| Profile export/import | — | MISSING |
| Questionnaire system | — | MISSING |
| Onboarding workflow | platform/onboarding.py | PARTIAL |
| Research-based parameters | — | MISSING |

### Visualization & Immersive (STUB/MISSING)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| Cymatics visualizer | cymatics/ | STUB |
| Visual entrainment (flicker/color) | — | MISSING |
| Audiovisual generator | — | MISSING |
| Spatial visual (3D patterns) | — | MISSING |
| Cross-modal sync (A/V/haptic) | — | MISSING |
| WebXR (VR/AR) | webxr/ | STUB |
| Babylon.js planetary viz | — | MISSING |
| Immersive experiences | immersive/ (148 LOC) | PARTIAL |

### Cosmic/Astrology (MISSING)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| CGP calculator (7 modules) | — | MISSING |
| Comprehensive astrology | — | MISSING |
| CGP real-time provider | — | MISSING |
| CGP temporal calculator | — | MISSING |
| Transit interpretations | — | MISSING |
| Space weather (API + alerts + HRV) | — | MISSING |
| Cosmic geometry | cosmic/ (119 LOC) | PARTIAL |

### Platform & Enterprise (PARTIAL/STUB)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| Auth (JWT) | platform/auth.py | PORTED |
| Membership/subscriptions | platform/membership.py | PARTIAL |
| Cloud sync | platform/cloud_sync.py | PARTIAL |
| Enterprise multi-tenant | enterprise/ (187 LOC) | PARTIAL |
| Multi-tenant white-label | multitenant/ | STUB |
| Privacy engine (GDPR/HIPAA) | — | MISSING |
| Production security | — | MISSING |
| Developer portal | — | MISSING |
| SDK partner program | sdk/ | STUB |
| Marketplace | marketplace/ | STUB |
| Notifications | notifications/ | STUB |
| Mobile platform | mobile/ (148 LOC) | PARTIAL |

### Community & Social (PARTIAL/STUB)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| Social community | community/ (365 LOC) | PARTIAL |
| Gamification | gamification/ (328 LOC) | PARTIAL |
| Multiperson sessions | — | MISSING |
| Progress analytics | analytics/ (305 LOC) | PARTIAL |

### Therapy (PARTIAL)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| 6 therapeutic frameworks | therapy/ (341 LOC) | PARTIAL |
| fNIRS integration | fnirs/ (316 LOC) | PARTIAL |

### Research & Data (STUB/MISSING)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| Research export (EDF+, CSV, HDF5) | research/ | STUB |
| Research collaboration | researchcollab/ | STUB |
| Research data hub | — | MISSING |
| Research platform | — | MISSING |
| Objective effectiveness | — | MISSING |

### Middleware & Security (PARTIAL)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| CORS | middleware/core.py | PORTED |
| Request ID | middleware/core.py | PORTED |
| Access logging | middleware/core.py | PORTED |
| Input validation (XSS/injection) | — | MISSING |
| Rate limiting | — | MISSING |
| Quota management | — | MISSING |
| Response caching | — | MISSING |
| Static cache headers | — | MISSING |
| Security headers (CSP, HSTS) | — | MISSING |

### Data & i18n (STUB/MISSING)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| i18n (8 languages) | i18n/ | STUB |
| Natural language commands | voice/ | STUB |
| Voice AI | voiceai/ | STUB |
| Educational content | — | MISSING |
| Content library | content/ | STUB |

### Database (PARTIAL)

| CCW Module | Fluctara Equivalent | Status |
|------------|-------------------|--------|
| SQLAlchemy ORM (44 models) | db/sessions.py (SQLite, 1 table) | PARTIAL |
| Query optimizer | — | MISSING |
| Migrations (Alembic) | — | MISSING |

### Frontend — fluctara.com (PARTIAL)

| CCW Feature | fluctara.com Status |
|-------------|-------------------|
| Main dashboard | IMPLEMENTED |
| Auth (login/register) | IMPLEMENTED |
| Session player | IMPLEMENTED (real-time EVS, audio) |
| Session list + detail | IMPLEMENTED |
| Settings | IMPLEMENTED |
| Biometric dashboard | IMPLEMENTED |
| Biofeedback page | IMPLEMENTED (closed-loop WS) |
| Group session UI | IMPLEMENTED (WS, chat, multi-participant) |
| Onboarding wizard | IMPLEMENTED (4-step) |
| Billing/Stripe | IMPLEMENTED (demo + live mode) |
| SCPN visualization | IMPLEMENTED (canvas oscillator ring) |
| Baseline calibration UI | IMPLEMENTED (4-step wizard) |
| Protocol management UI | IMPLEMENTED (search + filter) |
| Analytics/charts | IMPLEMENTED (4 chart types) |
| Export | IMPLEMENTED (CSV/JSON) |
| Light theme | IMPLEMENTED (toggle + OS auto-detect) |
| Mobile responsive (<480px) | IMPLEMENTED (44px targets, scroll) |
| WCAG 2.1 AA | IMPLEMENTED (contrast, ARIA, skip link) |
| Lazarus page | DROPPED (engine-only, no dedicated UI needed) |
| Body atlas | DROPPED (future iteration) |

---

## Roadmap Phases

### Phase U — Middleware Hardening + Database Foundation

**Priority:** HIGH (blocks production deployment)
**Estimated scope:** ~15 files, ~40 tests

1. Port input validation middleware (XSS/injection prevention)
2. Port rate limiting middleware (per-IP)
3. Port security headers middleware (CSP, HSTS, X-Frame-Options)
4. Add response caching middleware
5. Migrate from raw SQLite to SQLAlchemy ORM
6. Define core models (User, Profile, Session, Preset, Biometric)
7. Add Alembic migration infrastructure
8. Tests for all middleware + DB layer

### Phase V — User Profiles + Personalization

**Priority:** HIGH (core product differentiator)
**Estimated scope:** ~12 files, ~35 tests

1. Port user profile system (birth data, biometrics, constitutional assessment)
2. Port personalization engine (frequency mapping by user profile)
3. Port SCIP personalization engine (adaptive protocol selection)
4. Port preset manager (user-facing CRUD)
5. Port questionnaire system (templates, responses, statistics)
6. Port IAF calibration (if not already covered by protocols/iaf.py)
7. Port research-based parameters (evidence-validated frequencies)
8. REST endpoints + tests

### Phase W — Advanced Protocols + Clinical

**Priority:** HIGH (clinical credibility)
**Estimated scope:** ~15 files, ~45 tests

1. Flesh out VIBRANA engine (from 119 LOC stub to full port)
2. Flesh out Lazarus recovery engine (from 119 LOC stub to full port)
3. Port GENUS protocol + cognitive battery
4. Port 40Hz gamma clinical protocol
5. Port gamma clinical protocol
6. Port adaptive protocol engine (dynamic sequencing)
7. Port clinical reports (PDF generation)
8. Port terminology service (SNOMED, ICD-10 basics)
9. Flesh out clinical validation framework
10. REST endpoints + tests

### Phase X — AI & Predictive Intelligence

**Priority:** MEDIUM (value-add, not blocking)
**Estimated scope:** ~12 files, ~30 tests

1. Port AI brain coach engine
2. Port AI protocol optimizer (Bayesian parameter tuning)
3. Port session predictor (ML-based outcome prediction)
4. Port predictive correlation engine
5. Flesh out advanced AI engine (from 160 LOC)
6. Flesh out wellness AI (from 244 LOC)
7. Port signature aggregator (multi-sensor fusion)
8. REST endpoints + tests

### Phase Y — Visualization + Immersive

**Priority:** MEDIUM (UX differentiator)
**Estimated scope:** ~10 files, ~25 tests

1. Implement cymatics visualizer (from stub)
2. Port visual entrainment controller (flicker/color)
3. Port audiovisual generator (synchronized A/V)
4. Port cross-modal sync (audio-visual-haptic)
5. Implement WebXR foundation (from stub)
6. REST + WebSocket endpoints + tests

### Phase Z — Cosmic Geometry Protocol

**Priority:** LOW (niche feature, port if user demand warrants)
**Estimated scope:** ~8 files, ~20 tests

1. Port CGP calculator
2. Port CGP temporal calculator
3. Port transit interpretations
4. Port space weather API + HRV correlation
5. Flesh out cosmic/ module (from 119 LOC)
6. REST endpoints + tests

### Phase AA — Platform & Enterprise Hardening

**Priority:** MEDIUM (required for production SaaS)
**Estimated scope:** ~18 files, ~40 tests

1. Port privacy engine (GDPR anonymization, HIPAA safeguards)
2. Port production security module
3. Flesh out enterprise multi-tenant (from 187 LOC)
4. Flesh out membership/subscription engine
5. Implement multi-tenant white-label (from stub)
6. Port profile export/import
7. Port error recovery / resilience patterns
8. Implement notifications (from stub)
9. REST endpoints + tests

### Phase AB — Community + Social

**Priority:** MEDIUM (engagement)
**Estimated scope:** ~8 files, ~25 tests

1. Flesh out community module (from 365 LOC)
2. Flesh out gamification system (from 328 LOC)
3. Port multiperson/group sessions
4. Flesh out analytics engine (from 305 LOC)
5. Port progress analytics (longitudinal tracking — original Phase U candidate)
6. REST + WebSocket endpoints + tests

### Phase AC — Research + Data Export

**Priority:** MEDIUM (academic partnerships)
**Estimated scope:** ~8 files, ~20 tests

1. Implement research export (EDF+, CSV, HDF5) from stub
2. Implement research collaboration from stub
3. Port research data hub
4. Port objective effectiveness (pre/post scoring)
5. REST endpoints + tests

### Phase AD — i18n, Voice, Content

**Priority:** LOW (growth features)
**Estimated scope:** ~10 files, ~20 tests

1. Implement i18n engine (from stub, start with en + cs)
2. Implement voice commands (from stub)
3. Implement voice AI (from stub)
4. Implement content library (from stub)
5. Port educational content
6. Port natural language command parsing
7. REST endpoints + tests

### Phase AE — Marketplace + SDK + Developer Portal

**Priority:** LOW (ecosystem, post-launch)
**Estimated scope:** ~8 files, ~15 tests

1. Implement marketplace (from stub)
2. Implement SDK distribution (from stub)
3. Port developer portal
4. Port SDK partner program
5. Implement federated learning (from stub)
6. REST endpoints + tests

### Phase AF — Frontend Completion (fluctara.com)

**Priority:** HIGH (runs in parallel with backend phases)
**Estimated scope:** ~25 components, ~30 tests

Batch 1 (with Phase U-V):
1. Onboarding wizard
2. Baseline calibration UI
3. Billing/Stripe integration
4. User preferences UI

Batch 2 (with Phase W-X):
5. Biometric dashboard
6. Protocol management UI (admin)
7. Analytics/charts dashboard
8. Session export

Batch 3 (with Phase Y-AB):
9. SCPN state visualization
10. Biofeedback real-time page
11. Group session UI
12. Session replay

Batch 4 (polish):
13. Light theme
14. Mobile responsive (<480px)
15. Accessibility audit (WCAG 2.1 AA)

---

## Phase Completion Status (updated 2026-03-29)

| Phase | Name | Status | Commit |
|-------|------|--------|--------|
| U | Middleware + Database | **COMPLETE** | (pre-existing) |
| V | Profiles + Personalization | **COMPLETE** | `624cd4c` |
| W | Advanced Protocols + Clinical | **COMPLETE** | `ebc1ee2` |
| X | AI & Predictive Intelligence | **COMPLETE** | `c53bfe7` |
| Y | Visualization + Immersive | **COMPLETE** | (pre-existing) |
| Z | Cosmic Geometry Protocol | **COMPLETE** | (pre-existing) |
| AA | Platform & Enterprise | **COMPLETE** | (pre-existing) |
| AB | Community + Social | **COMPLETE** | (pre-existing) |
| AC | Research + Data Export | **COMPLETE** | (pre-existing) |
| AD | i18n, Voice, Content | **COMPLETE** | (pre-existing) |
| AE | Marketplace + SDK | **COMPLETE** | (pre-existing) |
| AF | Frontend (fluctara.com) | **COMPLETE** | `dc0ff0b` |

---

## Feature Count (actual as of 2026-03-29)

| Metric | CCW Standalone | Fluctara (actual) |
|--------|---------------|-------------------|
| Python modules | 259 | 280+ |
| Rust crates | 6 | 11 (superset) |
| REST endpoints | 355+ | 200+ |
| WebSocket streams | 16 | 10 |
| Device integrations | 25+ | 30+ (superset) |
| Test count | ~200 | 1,570+ (engine) + 134 (frontend) |
| DB models | 44 (SQLAlchemy) | 17 (SQLAlchemy) |
| i18n languages | 8 | 30+ |
| Frontend pages | 10 (HTML) | 19 (SvelteKit) |

---

## Modules Safe to Drop (CCW-only, not needed in Fluctara)

| CCW Module | Reason to skip |
|------------|---------------|
| `app.py` (14,482 LOC monolith) | Replaced by modular FastAPI routers |
| Phase endpoint files (78 modules) | Replaced by domain-organized routes |
| `supabase_client.py` | Fluctara uses own auth + SQLAlchemy |
| `maop_integration.py` / `maop_bridge_api.py` | MAOP is separate product |
| `arsis_router.py` / `arsis_closedloop_integration.py` | Legacy device, discontinued |
| `run_ccw_app.py` | Replaced by `fluctara serve` CLI |
| Babylon.js 3D visualization | Replaced by SvelteKit frontend approach |
| Static HTML pages (10) | Replaced by SvelteKit components |
| Static JS (121 files) / CSS (50+ files) | Replaced by SvelteKit build |

---

## Definition of Done: CCW Parity — ACHIEVED

Fluctara achieves CCW parity when:

1. ~~Every CCW domain capability listed above is either PORTED, deliberately DROPPED (with rationale), or scheduled~~ — **DONE**
2. ~~All PARTIAL modules are fleshed out to match CCW's feature scope~~ — **DONE**
3. ~~All STUB modules either have real implementations or are reclassified as DROPPED~~ — **DONE**
4. ~~`fluctara serve` starts a server that can handle every workflow CCW handled~~ — **DONE**
5. ~~`fluctara.com` frontend covers every user-facing flow CCW's HTML pages covered~~ — **DONE** (19 pages, 134 frontend tests)
6. ~~Test count exceeds CCW's~~ — **DONE** (1,570+ engine + 134 frontend)

**All phases U–AF COMPLETE as of 2026-03-29.** CCW Standalone becomes archive-only. All development continues in Fluctara.
