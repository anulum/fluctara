<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — python packages documentation
-->

# Python Packages

The Python layer at `src/fluctara/` contains 79 domain packages, each encapsulating a self-contained area of functionality. This page provides a complete inventory.

## Engine Architecture

Most domain packages follow a two-engine pattern:

- **In-memory engine** (`engine.py`) — Stateless or session-scoped logic. Fast, no database dependency. Used for computation and real-time processing.
- **ORM engine** (`orm_engine.py`) — Persistent variant inheriting from `PersistentEngineMixin`. Stores entities in the `GenericStore` table with transparent JSON serialisation.

The `PersistentEngineMixin` provides:

- `_store(entity_type, entity_id, data, user_id=None)` — persist a dict as JSON
- `_load(entity_type, entity_id)` — load by type and ID
- `_delete(entity_type, entity_id)` — remove an entity
- `_list_entities(entity_type, user_id=None, limit=100)` — list with optional user filter

This pattern lets the API layer choose between ephemeral and persistent operation based on whether a database is configured.

## Capability Discovery

`fluctara.contracts.capability` is the strict Python mirror of the Rust-owned descriptor, discovery-event, negotiation-request, and negotiation-result wire contracts. `fluctara.devices.capability` provides owner-scoped lifecycle persistence and deterministic negotiation through `GenericStore` under the `device_capability` engine.

## Adapter Replay Conformance

`fluctara.contracts.conformance` mirrors the Rust-owned replay suite and hash-bound receipt records. `fluctara.devices.conformance` owns deterministic pathology and lifecycle replay plus the vendor-neutral plug-in protocol. `fluctara.devices.frames` constructs canonical signal frames and isolates the legacy device-data projection. A passing receipt remains replay evidence and cannot create a qualification claim.

## Device Bench Qualification

`fluctara.contracts.device_bench` defines the session-capture, bench-record and unit-inventory records that the Rust `fluctara-types::device_bench` module mirrors. `fluctara.devices.bench` records live BrainFlow sessions through the production adapter, replays them, measures them, evaluates them against cited procedures, and derives the qualification ladder from committed evidence; `fluctara.devices.bench.commands` implements `fluctara device-bench`. A bench record is verification evidence for a qualification claim and changes no catalogue status by itself.

## Smartwatch Edge Sync

`fluctara.contracts.edge_sync` mirrors the Rust-owned platform evidence, edge-node, event and hash-bound receipt records. `fluctara.devices.edge_sync` owns deterministic permission, bounded-buffer, relay, acknowledgement, correction, ordering, clock-epoch and cursor-recovery replay. Neither module connects to a provider or qualifies physical hardware.

## Privacy-Sovereign Edge Runtime

`fluctara.edge_runtime` is the client-agnostic reference runtime for approved Fluctara applications. Cohesive modules separate package and runtime contracts, sync contracts, canonical encrypted values, storage records, authority policy, SQLite custody, orchestration and the local process interface.

The runtime reuses `fluctara.protocol_compiler` rather than maintaining an edge-only safety implementation. Raw samples remain transient; AES-256-GCM protects packages and derived-event payloads, a SHA-256 chain protects recovery, and purpose-scoped projection admits only a closed non-raw field vocabulary. Restarts require fresh compilation and offline transition stops runnable state.

## Qualification Registry

`fluctara.contracts.qualification` mirrors the Rust-owned exact-tuple claim, evidence, status, and audit contracts. `fluctara.qualification.registry` stores immutable owner-scoped versions and hash-chained operator events in the dedicated qualification tables. Capability discovery remains an input and never promotes connection to qualification.

## Programme Catalogue

`fluctara.contracts.programme_catalogue` owns the strict stable identity, immutable version, lifecycle, asset, local SKU, collection, audit, and export records. `fluctara.programmes.store` persists normalised owner-scoped state, durable idempotency results, optimistic revisions, append-only version and membership histories, and a hash-chained mutation trail.

`fluctara.api.v1.programmes` exposes authenticated owner reads and operator-only mutations. A local SKU is metadata only: it cannot represent a provider product, provider price, order, payment, entitlement, or publication.

## Catalogue Projection

`fluctara.contracts.catalogue_projection` defines the strict anonymous product and collection response records. `fluctara.catalogue.projection` derives them deterministically from one configured owner's complete programme export and caches only by the complete source digest, locale, currency, and policy version. `fluctara.api.v1.catalogue` exposes three public `GET` routes and honours projection-digest conditional requests.

The projection is deliberately non-fielding. Artwork alone cannot make a programme available, local SKU metadata remains unapproved and provider-free, and the closed structured-data contract cannot emit a Schema.org `Offer`.

## One-Time Commerce

`fluctara.contracts.commerce` owns strict provider-independent order, payment-attempt, entitlement, gift, dispute, refund, and bounded download-grant records. `fluctara.commerce.store` owns order and payment transitions, `fluctara.commerce.grants` owns revocation and bounded grant use, and `fluctara.commerce.persistence` centralises owner-scoped snapshots, durable idempotency, and the append-only predecessor-linked event trail. The commerce domain validates an active local SKU and exact programme assets but never contacts a provider or returns asset bytes or locations.

`fluctara.api.v1.orders` exposes account-scoped reads, single-use guest and gift claims, bounded grant redemption, and operator-only payment-state mutation. `FLUCTARA_COMMERCE_OWNER_ID` and the dedicated token secret both fail closed when absent. One-time entitlements explicitly coexist with, and never mutate, subscription entitlements.

## Protocol Package Compiler

`fluctara.contracts.protocol_package` mirrors the Rust-owned package, migration, request, and result records. `fluctara.protocol_compiler` is a pure deterministic compiler that binds content-addressed packages to exact profile/context digests, capability revisions, and active qualification claims. It can substitute only named scalar segment targets inside package safety limits; generated proposals cannot change constraints or structure.

## Procedural Soundscape Library

`fluctara.audio.soundscape_library` mirrors the Rust-owned versioned procedural-source catalogue and builds deterministic, hash-bound asset packages. Rust owns source identity, lifecycle, provenance, absolute-frame rendering, repetition/transient observations, and the source PCM manifest. Python verifies that evidence, applies the v2 Audio Quality Kernel, encodes bounded mono PCM16/PCM24/float32 WAVE variants, records decoded codec observations, and writes a deterministic passport archive.

The first library is repository-owned and procedural-only. It cannot accept an asset path or infer a field recording, location, microphone, natural capture, wildlife event, or third-party licence. Withdrawn versions remain visible but cannot build. Standalone packages cannot claim carrier preservation; programme packages fail closed unless an exact passing AUD-009 environmental-mix receipt binds the same source ID, generator version, seed, and PCM hash.

## COSMIC Sonification Compiler

`fluctara.cosmic.sonification` compiles bounded datasets and embedded cosmic provenance snapshots into versioned sinusoidal IR and deterministic audition packages. Explicit mapping ranges, scaling, outlier handling, missingness, uncertainty, staleness and time compression remain visible in the passport. Python owns package composition and the Audio Quality Kernel decision; the phase-continuous numerical renderer is Rust-owned with a documented Python fallback. The PyO3 boundary lives in its own `sonification` module rather than adding implementation to the legacy aggregate binding file.

## Intervention Evidence Graph

`fluctara.contracts.evidence_graph` mirrors the Rust-owned immutable graph revision, object, relation and summary contract. `fluctara.evidence.graph` owns the isolated SQLite authority. It maps raw owner-scoped subject IDs to random pseudonyms outside graph revisions, appends whole-graph corrections, authenticates the revision chain and head, and exports no raw subject identity.

Typed objects retain exact versions and distinguish present, missing and withdrawn evidence. Typed relationships preserve provenance, delivery, observation, authorisation, support and contradiction. The vocabulary cannot express causation; every graph, query and export declares `causal_conclusion=not_inferred`.

## Core Infrastructure

| Package      | Description                                                                                                     |
|--------------|-----------------------------------------------------------------------------------------------------------------|
| `server`     | FastAPI application factory (`create_app()`)                                                                    |
| `config`     | Runtime configuration management                                                                                |
| `cli`        | Command-line interface (`serve`, `generate`, `calibrate`, `conformance`, `device-bench`, `edge-sync` and production operations) |
| `db`         | SQLAlchemy ORM: 16 models, Alembic migrations, `GenericStore`                                                   |
| `middleware` | Security headers, input validation, rate limiting, CORS, logging                                                |
| `platform`   | Auth, membership, onboarding, presets                                                                           |

## Signal Processing & Physics

| Package          | Description                                                                                                                        |
|------------------|------------------------------------------------------------------------------------------------------------------------------------|
| `audio`          | Audio synthesis facade, v2 quality kernel, carrier-preserving environmental mixer, and governed procedural-source package pipeline |
| `biometrics`     | HRV analysis, EEG band powers, coherence metrics, closed-loop engine                                                               |
| `closedloop`     | Closed-loop adaptation coordinator (bridges EVS + biometrics)                                                                      |
| `entrainment`    | Protocol management, phase sequencing, adaptive transitions                                                                        |
| `evs`            | Entrainment Verification Score computation (0–100)                                                                                 |
| `scpn`           | SCPN bridge: Python↔Rust UPDE interface, parameter management                                                                      |
| `cymatics`       | Cymatics visualisation: Chladni, Faraday, Lissajous patterns                                                                       |
| `immersive`      | Immersive audio environments (noise types, spatial scenes)                                                                         |
| `temporal`       | Signal-level temporal analysis: cycle detection (FFT), trend, prediction, cross-correlation, template matching                     |
| `sacredgeometry` | Sacred geometry entrainment patterns (public surface branded VIBRANA)                                                              |
| `somatic`        | Somatic routing, haptic feedback SDK, body-map scoring                                                                             |

## Clinical & Protocols

| Package              | Description                                                                                                    |
|----------------------|----------------------------------------------------------------------------------------------------------------|
| `clinical`           | Outcome tracking (PHQ-9, GAD-7, ISI instruments), FHIR R4 export                                               |
| `clinicalcert`       | Regulatory reference content with sources; trial records as supplied (a ClinicalTrials.gov number only if the caller gives one, stored unverified); procedure codes without rates |
| `clinicalvalidation` | Instruments, randomisation, adverse events, statistical analysis                                               |
| `protocols`          | 10+ protocol definitions (gamma, vagus, HRV, tinnitus, ANS, breath, chronotype, cross-modal, IAF, theta-gamma) |
| `protocolgen`        | Dynamic protocol generation/synthesis engine                                                                   |
| `sleep`              | Sleep stage analysis, sleep protocols                                                                          |
| `therapy`            | Scripted sessions in 6 frameworks (CBT, ACT, DBT, MI, MBCT, SF), exercises, profiles, mood entries             |
| `wellness`           | Questionnaires, crisis contacts, self-harm and distortion cues, self-rating trends, fixed-weight rule statements |
| `fnirs`              | fNIRS (near-infrared spectroscopy) signal processing                                                           |

## Intelligence & Analytics

| Package           | Description                                                     |
|-------------------|-----------------------------------------------------------------|
| `intelligence`    | Analytics core, recommender, optimiser, coach, knowledge layer  |
| `analytics`       | Session metrics, goals, trends, personalised insights           |
| `advancedai`      | Biorhythm prediction, adaptive protocols, AI coaching           |
| `predictive`      | Predictive models, health forecasting                           |
| `personalization` | User resonance profile builder, SCIP (personalisation protocol) |
| `reporting`       | Report generation and export (JSON, CSV, PDF)                   |
| `wellnessai`      | Recorded wellness values, direction-aware trends, fixed-weight scores, suggestions |

## Devices & Hardware

| Package      | Description                                                                                                                                                                                                                                                                                                                                                                                                               |
|--------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `devices`    | Device adapters, canonical frame construction, deterministic replay conformance, device manager and discovery. Catalogue entries include: Muse 2/S, OpenBCI Cyton, Neurosity Crown, Emotiv EPOC X/Insight, FocusCalm (EEG); Polar H10/Verity, Oura Ring, WHOOP, Apple Watch, Fitbit (legacy API retired), Garmin, Samsung, Huawei, Withings, Eight Sleep (HR/HRV); EmotiBit, HeartMath, Lief, Spire, Apollo Neuro (biofeedback); Dexcom, FreeStyle Libre (CGM). |
| `hardwarev2` | Hardware v2 provider listing and refusals; no provider integration                                                                                                                                                                                                                                                                                                                                                        |
| `mobile`     | Mobile-specific optimisations and features                                                                                                                                                                                                                                                                                                                                                                                |

## Social & Platform

| Package         | Description                                                                       |
|-----------------|-----------------------------------------------------------------------------------|
| `community`     | Protocol sharing, group sessions, challenges, social profiles                     |
| `collab`        | Real-time collaboration channels and messaging                                    |
| `rewards`       | Levels, achievements, skill trees, challenges, opt-in leaderboard, friendships    |
| `marketplace`   | Developer registration, plugin publishing, installs, reviews, collections         |
| `notifications` | Legacy non-email notifications, rules, escalation, and preferences                |
| `hub`           | Hub/platform coordination                                                         |

## Enterprise & Research

| Package          | Description                                                |
|------------------|------------------------------------------------------------|
| `enterprise`     | Enterprise feature orchestration                           |
| `multitenant`    | Multi-tenant SaaS support (tenants, memberships, branding) |
| `research`       | Research framework (studies, protocols, data collection)   |
| `researchcollab` | Research collaboration across institutions                 |
| `federated`      | Federated learning coordination                            |
| `datacollection` | Data collection pipeline orchestration                     |

## Global & Localisation

| Package     | Description                       |
|-------------|-----------------------------------|
| `i18n`      | Internationalisation engine       |
| `globalexp` | Global expansion framework        |
| `voice`     | Voice analysis and synthesis      |
| `voiceai`   | Voice AI features                 |
| `sdk`       | Third-party SDK integration layer |

## Privacy & Security

| Package   | Description                                                      |
|-----------|------------------------------------------------------------------|
| `privacy` | GDPR/HIPAA consent management, data anonymisation, audit logging |
| `content` | Content library, educational materials                           |

## Experimental

| Package            | Description                                                                                                                  |
|--------------------|------------------------------------------------------------------------------------------------------------------------------|
| `cosmic`           | Astrology, sacred geometry, CGP orbital mechanics                                                                            |
| `spaceweather`     | Measured NOAA SWPC Kp and solar wind, storm-level alerts, and Kp correlation of supplied HRV readings |
| `coherencehealing` | Kuramoto coherence-healing simulator, 16-layer architecture (public surface branded Lazarus Protocol)                        |
| `webxr`            | WebXR/AR/VR support for immersive entrainment                                                                                |
| `expansion`        | Clinical expansion protocols and expansion packs                                                                             |
