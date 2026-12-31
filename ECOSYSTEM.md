<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Ecosystem map
-->

# The Fluctara Ecosystem

Fluctara turns named, inspectable audio parameters into listening sessions and
measures what happens during them. A person plans and plays a session in the web
app. The browser synthesises the sound locally in audio worklets and a
WebAssembly build of the native DSP engine. Optional sensors (heart rate, EEG,
breath) stream into a closed loop that adjusts the session within declared safety
bounds. The Python service keeps accounts, plans, recordings, evidence and
billing, renders files and exports, and serves the real-time channels. A Rust
workspace provides the numerical engines to the service, the browser and native
hosts.

This document maps the whole system: the repositories and runtimes, how a
request, a real-time stream and a listening session travel through them, what
every backend domain and native crate is for, how quality is enforced, and how a
release reaches production. It sits above [ARCHITECTURE.md](ARCHITECTURE.md),
which covers the backend's internal design decisions,
[PIPELINE.md](PIPELINE.md) for the signal and audio pipeline, and
[VALIDATION.md](VALIDATION.md) for the evidence behind each claim.

**Keeping it current.** The tables between `ecosystem` markers are generated
from the code by `python tools/ecosystem_inventory.py --write`, and the counts
between `metric` markers by `python tools/repo_metrics.py --write`. Unit tests
run both checks, so a new backend package, crate, WebSocket router or CI
workflow cannot land without this document changing too. The prose and diagrams
change with the architecture in the same unit of work (see
[§12](#12-keeping-this-document-current)).

## Contents

1. [At a glance](#1-at-a-glance)
2. [System context](#2-system-context)
3. [Repositories and runtimes](#3-repositories-and-runtimes)
4. [How things travel](#4-how-things-travel)
5. [Backend service](#5-backend-service)
6. [Native engine](#6-native-engine)
7. [Web application](#7-web-application)
8. [Devices and biosignals](#8-devices-and-biosignals)
9. [Quality system](#9-quality-system)
10. [Release and deployment](#10-release-and-deployment)
11. [Documentation map](#11-documentation-map)
12. [Keeping this document current](#12-keeping-this-document-current)

## 1. At a glance

| Surface | Size |
| --- | ---: |
| Python modules in the `fluctara` package | <!-- metric:python_modules -->1,400+<!-- /metric --> |
| Python packages | <!-- metric:python_packages -->120+<!-- /metric --> |
| REST routers / REST operations | <!-- metric:rest_routers -->210+<!-- /metric --> / <!-- metric:rest_operations -->2,300+<!-- /metric --> |
| WebSocket routers / WebSocket endpoints | <!-- metric:ws_routers -->14<!-- /metric --> / <!-- metric:ws_endpoints -->24<!-- /metric --> |
| Database models / persistent stores | <!-- metric:db_models -->77<!-- /metric --> / <!-- metric:persistent_stores -->68<!-- /metric --> |
| Rust crates / Rust modules | <!-- metric:rust_crates -->20<!-- /metric --> / <!-- metric:rust_modules -->240+<!-- /metric --> |
| Tests (Python + Rust) | <!-- metric:total_tests -->20,000+<!-- /metric --> |
| Sphinx reference pages | <!-- metric:sphinx_pages -->130+<!-- /metric --> |

The stack in one line: **Python 3.14+ with FastAPI, Starlette, Pydantic and
SQLAlchemy** for the service; **Rust 2024** for the engines, bound to Python with
PyO3, to the browser with WebAssembly and to native hosts through a versioned C
ABI and UniFFI; **Next.js and React with TypeScript**, exported as static files,
for the web app; **Caddy** in front; **SQLite** stores by default, with
**PostgreSQL/TimescaleDB** parity and an optional **Redis** fan-out backplane.

## 2. System context

```mermaid
flowchart LR
    person([Listener / researcher / operator])
    subgraph browser[Browser]
        app[Web app<br/>Next.js static export]
        worklets[Audio worklets<br/>+ WASM DSP engine]
        sw[Service worker<br/>offline listening]
    end
    subgraph edge[Server edge]
        caddy[Caddy<br/>TLS, CSP, compression,<br/>static files]
    end
    subgraph service[Python service]
        api[FastAPI app<br/>REST + WebSocket]
        workers[Lifespan workers<br/>render queue, exports,<br/>security notices, recovery drain]
        engine[fluctara_engine<br/>PyO3 native module]
    end
    subgraph data[Data]
        sqlite[(SQLite stores<br/>auth, mail, billing,<br/>rights, evidence ...)]
        orm[(ORM database<br/>SQLite or PostgreSQL)]
        redis[(Redis backplane<br/>optional)]
        media[(Media and<br/>paid assets)]
    end
    devices[Sensors<br/>BLE, LSL, BrainFlow]
    ext[External services<br/>payments, mail, object storage,<br/>space weather, error tracking]

    person --> app
    app --> worklets
    app --> sw
    app -- HTTPS /api --> caddy
    app -- WSS /ws --> caddy
    caddy --> api
    caddy -- static files, WASM, media --> app
    api --> engine
    api --> sqlite
    api --> orm
    api --> redis
    api --> media
    workers --> sqlite
    workers --> orm
    devices -- Web Bluetooth --> app
    devices -- native drivers --> api
    api --> ext
```

The browser does the listening: sound is synthesised locally, so a session keeps
playing through network loss, and the offline vault can hold a leased session.
The service never streams audio for live listening; it renders files (exports,
previews, paid assets) and carries control, sensor and evidence data.

## 3. Repositories and runtimes

| Part | Where | Language and runtime | Ships as |
| --- | --- | --- | --- |
| Backend service | this repository, `src/fluctara/` | CPython 3.14–3.15, FastAPI on Uvicorn | Python wheel `fluctara`, console script `fluctara` |
| Native engine | this repository, `fluctara-rs/` | Rust 2024 workspace | PyO3 module `fluctara_engine`, `fluctara_wasm_bg.wasm`, C-ABI/UniFFI host library |
| Database migrations | `src/fluctara/db/migrations/` | Alembic | applied by the deploy scripts |
| Contracts and schemas | `src/fluctara/contracts/`, `schemas/` | Pydantic models, JSON Schema | shared by service, app and SDKs |
| Operations | `deploy/`, `operations/`, `Dockerfile`, `docker-compose*.yml` | shell, containers | release and update scripts |
| Manual and reference | `docs/manual/` (MkDocs), `docs/sphinx/` (Sphinx) | Markdown, reStructuredText | documentation site |
| Benchmarks and validation | `benchmarks/`, `validation/`, `tools/` | Python, Rust | recorded results cited by the docs |
| Web application | the `fluctara-app` repository | TypeScript, Next.js and React, Web Audio, Web Bluetooth | static export served by Caddy |
| Edge configuration | `fluctara-app/operations/caddy/fluctara.caddy` | Caddyfile | the production site block |

## 4. How things travel

### 4.1 An HTTP request

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant C as Caddy
    participant M as Middleware stack
    participant R as Router (lazy)
    participant D as Domain service
    participant S as Store
    B->>C: HTTPS /api/v1/...
    C->>C: TLS, security headers, compression rules
    C->>M: reverse proxy to the service
    M->>M: request id, size and input validation,<br/>rate limits, metrics and tracing (when enabled)
    M->>R: route by template
    R->>R: authenticate (signed token or session cookie),<br/>authorise, validate the body (Pydantic)
    R->>D: call the domain function
    D->>S: owner-scoped read or write in a transaction
    S-->>D: rows
    D-->>R: domain result
    R-->>B: JSON response (problem details on errors)
```

Routers are registered as lazy proxies: `import fluctara.server` stays small,
and each router module loads the first time the application assembles its
routes. The start-up guards in `tests/unit/test_startup.py` hold the cold import
under its module budget and keep heavy libraries out of it.

### 4.2 Real-time channels

WebSocket endpoints live under `/ws/*`. Each frame is bounded, typed and
validated; refusals are fixed messages rather than free-form errors.
`/ws/group` fans out to every room member through per-connection send queues
that drop the oldest frame under backpressure and count every drop. With Redis
configured, fan-out crosses processes through the backplane.

```mermaid
flowchart LR
    client[App client] <-- WSS --> caddy[Caddy /ws/*]
    caddy <--> mw[Metrics middleware<br/>counts accepted connections]
    mw <--> ep[WebSocket endpoint]
    ep --> mailbox[Per-connection mailbox<br/>bounded, drop-oldest]
    ep <--> domain[Domain engines<br/>closed loop, EVS, SCPN, SSGF ...]
    ep <--> backplane[(Redis backplane<br/>optional)]
```

<!-- ecosystem:begin websockets -->
| Router module | Summary |
| --- | --- |
| `fluctara.ws.evs` | EVS WebSocket endpoint — real-time entrainment verification scoring. |
| `fluctara.ws.entrainment` | Entrainment WebSocket endpoint — real-time protocol phase streaming. |
| `fluctara.ws.scpn` | SCPN WebSocket endpoint — real-time UPDE and compiled Kuramoto-Sakaguchi-PRC streaming. |
| `fluctara.ws.ssgf` | Stream bounded compiled geometry with deliberate, fixed protocol refusals. |
| `fluctara.ws.closedloop` | WebSocket endpoint for closed-loop adaptation events and live sensor-bus frames. |
| `fluctara.ws.devices` | WebSocket endpoint for device control and real-time EEG/HR streaming. |
| `fluctara.ws.orchestrator` | WebSocket endpoint for autonomous session orchestrator. |
| `fluctara.ws.notifications` | WebSocket endpoint for real-time notification delivery. |
| `fluctara.ws.group_session` | WebSocket endpoint for real-time group session synchronisation. |
| `fluctara.ws.cymatics` | Bounded text-JSON cymatics streaming with recoverable fixed input refusals. |
| `fluctara.ws.breath_pacer` | Breath pacer WebSocket — real-time phase streaming with HRV coherence. |
| `fluctara.ws.lazarus` | Lazarus protocol WebSocket — real-time phase evolution and healing state. |
| `fluctara.ws.vibrana` | VIBRANA entrainment WebSocket — real-time geometry and sync updates. |
| `fluctara.ws.compat` | Legacy CCW websocket aliases on top of the current WS stack. |
<!-- ecosystem:end websockets -->

### 4.3 A listening session end to end

```mermaid
sequenceDiagram
    autonumber
    actor P as Person
    participant A as Web app
    participant W as Audio worklets + WASM
    participant X as Sensor bus
    participant S as Service
    P->>A: choose a plan or preset
    A->>S: fetch the session plan and safety limits
    S-->>A: compiled plan (carriers, beats, dose limits)
    A->>W: start synthesis in the audio worklets
    W-->>P: sound, rendered locally
    opt a sensor is connected
        X-->>A: heart rate, EEG or breath frames
        A->>S: stream frames over the closed-loop channel
        S-->>A: bounded parameter adjustments
        A->>W: apply them with de-click ramps
    end
    A->>S: session delivery events and outcome
    S->>S: history, evidence and progress records
```

Safety is enforced on both sides: the plan carries acoustic and visual dose
limits, the app's sensory-load governor and the worklets clamp what they render,
and the service refuses adjustments outside the declared bounds.

## 5. Backend service

### 5.1 Application assembly

`fluctara.server.create_app()` builds the FastAPI application:

- **Configuration** comes from the environment through `fluctara.config`. Production
  refuses to start without its required secrets and the at-rest protection key.
- **The middleware stack** adds security headers, request identifiers, input and
  size validation, rate limits, access logging, and, when enabled, Prometheus
  metrics (served on loopback only at `/metrics`) and OpenTelemetry tracing.
- **Routers** come from the lazy registry in `fluctara.api.v1.registry`: one list
  of REST routers and one of WebSocket routers.
- **The lifespan** warms the routes and resumes the audio render queue and
  Studio exports. It drains pending passkey-recovery handoffs (and keeps draining
  them), runs the security-notice worker, and joins the Redis backplane when one
  is configured.

The CLI (`fluctara serve`, `fluctara ops ...`) starts the server and runs the
operational safeguards: verified SQLite backups and restores, recovery bundles
and recovery drills.

### 5.2 Domain map

Every top-level package and module of `fluctara` belongs to one domain. The
summaries are the packages' own docstrings; a dash marks a package that has
none yet.

<!-- ecosystem:begin domains -->

#### Service core and API surface

| Package | Summary |
| --- | --- |
| `api/` | Versioned HTTP endpoints for Fluctara. |
| `ws/` | Live WebSocket routes for device, engine and session streams. |
| `server.py` | Fluctara FastAPI application factory. |
| `cli/` | Fluctara CLI entry point. |
| `config.py` | Centralised configuration loaded from environment variables. |
| `logging.py` | Structured logging configuration via structlog. |
| `middleware/` | Middleware: security headers, input validation, rate limiting, request ID, access logging. |
| `contracts/` | Versioned cross-runtime contracts owned by the Fluctara core. |
| `canonical.py` | The one canonical JSON encoding, and the distinction that must not be lost. |
| `constants.py` | Physical constants used by Fluctara, each taken from one named source. |
| `utc_instants.py` | Offset-aware instants normalised to UTC, refused as field errors when they cannot be. |
| `session_time.py` | Interpret session clock values without consulting the host's local time zone. |
| `size_limits.py` | Byte limits that the server reads at import time. |
| `first_use.py` | One maker for each object that a process creates at its first use. |
| `refusals.py` | Keep authored validation messages separate from library diagnostics. |
| `i18n/` | Locale resources and translation services. |
| `webhooks/` | Shared webhook replay records. |

#### Accounts, commerce and platform

| Package | Summary |
| --- | --- |
| `platform/` | Accounts and access: users, tokens, MFA, passkeys, tiers, presets, onboarding. |
| `multitenant/` | Tenant services and persistence for multi-tenant deployments. |
| `enterprise/` | Enterprise account services and persistence. |
| `billing/` | Subscription billing, grants and listening admission. |
| `commerce/` | Provider-independent one-time commerce domain. |
| `licensing/` | What a buyer may do with a delivered file, stated once and carried in it. |
| `marketplace/` | Plugin catalogues, developer terms and installation records. |
| `sdk/` | White-label SDK records, persistent stores and in-memory developer tooling. |
| `embed/` | Embeddable biometric-triggered regulation SDK. |
| `mail/` | Durable, policy-gated mail automation boundaries. |
| `notifications/` | Notification records, alert rules and in-memory and persistent stores. |
| `workspaces/` | Read-only adapters over existing domain custody; no global imports. |
| `catalogue/` | Deterministic public-safe catalogue projection. |
| `hub/` | Partner integration registry, webhook dispatch and sandbox settings. |

#### Audio, studio and sensory output

| Package | Summary |
| --- | --- |
| `audio/` | Audio synthesis — binaural, isochronic, noise, spatial, mixing. |
| `audiovisual/` | Deterministic local production for Fluctara audiovisual channel films. |
| `generation/` | Renderers behind the legacy multi-carrier and multichannel generation routes. |
| `studio/` | Saved Audio Studio projects and effective renderer settings. |
| `cymatics/` | Cymatic signal studies, workspace state and shareable pattern images. |
| `visualization/` | Visual entrainment and audiovisual synchronisation. |
| `immersive/` | Immersive scene persistence and spatial audio experiences. |
| `webxr/` | Extended reality session management and storage. |
| `voice/` | Voice command recognition and suggestions. |
| `voiceai/` | Voice analysis, guided experiences and soundscape rendering. |
| `sacredgeometry/` | Geometric visualisation and associated audio synthesis. |

#### Sessions, protocols and personalisation

| Package | Summary |
| --- | --- |
| `sessions/` | Autonomous session orchestrator — state machine for end-to-end entrainment. |
| `protocols/` | Entrainment protocols: clinical generators, breath pacing, templates and circadian timing. |
| `protocol_compiler/` | Pure deterministic protocol-package compiler. |
| `protocolgen/` | Generate staged session plans from profiles or shared templates and summarise outcomes. |
| `programmes/` | Programme catalogue, build, and offline authenticity services. |
| `entrainment/` | Entrainment protocol catalogue queries and caller-driven session state runner. |
| `evs/` | Entrainment Verification Score processing for streaming EEG. |
| `closedloop/` | Feedback coordination and adaptive frequency control. |
| `safety/` | Verify and erase exported physiological safety flight records. |
| `personalization/` | Personalisation: frequency mapping from user profile, dosha, chronotype, IAF, safety. |
| `scheduling/` | Owner-scoped, non-clinical audio planning. |
| `sleep/` | Sleep-stage observations, audio protocols and targeted memory reactivation. |
| `therapy/` | Therapy: scripted sessions, exercises, profiles, mood entries and questionnaire results. |
| `wellness/` | Wellness: self-report questionnaires, crisis support and conversation rules. |
| `wellnessai/` | Wellness values, trends, fixed-weight scores, recommendations and insights per account. |
| `coherencehealing/` | Simulate 16 coupled oscillators and resume owner-specific Lazarus sessions. |
| `timing/` | Public end-to-end timing qualification surface. |
| `temporal/` | Time series segmentation and temporal pattern analysis. |
| `normalisation/` | Map any device stream into one quality-weighted entrainment-control space. |
| `advancedai/` | Advanced AI models and inference services. |

#### Devices, biosignals and personal data

| Package | Summary |
| --- | --- |
| `devices/` | Device catalogue, capability discovery and the connection orchestrator. |
| `sensory_atlas.py` | Provide the website's pinned atlas data without shipping executable code to Devices. |
| `biometrics/` | Biometric signal processing + closed-loop feedback. |
| `fnirs/` | Functional near-infrared spectroscopy signal analysis. |
| `hardwarev2/` | Wearable provider surface for the hardware v2 routes. |
| `mobile/` | Mobile device and progressive web application support. |
| `replay/` | Device-free biosignal replay: read recorded files and stream them as windows. |
| `qualification/` | Device, measure, actuator and setup qualification registry. |
| `active_sensing/` | Fail-closed admission and evidence verification for active sensing. |
| `edge_runtime/` | Authenticated local protocol execution with explicit selective disclosure. |
| `context/` | Short-lived owner context events and readiness-input projections. |
| `health_data/` | A person's own wellness record: what an observation is, and what permits keeping it. |
| `profiles/` | Versioned, purpose-bound Body and Sensory Profile domain. |
| `datacollection/` | Research data collection: consents, data points, session outcomes and self-reports. |

#### Science, evidence and research

| Package | Summary |
| --- | --- |
| `scpn/` | SCPN physics integration — UPDE, SSGF, consciousness bridges, parameters. |
| `cosmic/` | Astronomical catalogues, ephemerides and sonification. |
| `spaceweather/` | Measured space weather from NOAA SWPC, alert conditions and HRV–Kp correlation. |
| `lif.py` | Bounded normalised forward-Euler LIF simulation, without measured brain data. |
| `lif_store.py` | Persist validated controls in the existing owner-scoped generic SQL store. |
| `causal/` | Deterministic offline micro-randomisation and causal calibration. |
| `experiments/` | Frozen N-of-1 self-tracking protocols and descriptive analysis. |
| `evidence/` | Logically isolated intervention evidence authorities. |
| `evidence_findings/` | Append-only evidence-finding persistence and read-only policy projections. |
| `claims/` | Evidence-bound claim lifecycle and accountable review. |
| `clinical/` | Score assessments, track outcomes and export session data for reporting. |
| `clinicalcert/` | Expose in-memory submission and trial records alongside reference procedure codes. |
| `clinicalvalidation/` | Clinical validation: instruments, randomisation, studies, statistics, regulatory, exports. |
| `research/` | Research studies: in-memory suite, ORM store behind the routes, and data exports. |
| `researchcollab/` | Research collaboration records and stores for studies and dataset versions. |
| `outcomes/` | Outcome and endpoint registry services. |
| `parity/` | Behavioural parity comparison helpers. |
| `stats.py` | Cumulative distribution and quantile functions for statistical inference. |
| `_scipy_stats.py` | SciPy distribution kernels for the public statistics functions. |
| `dp.py` | Calibrated differential-privacy primitives. |
| `federated/` | Federated participant registration, coordination and aggregation. |
| `predictive/` | Health trend analysis, predictive metrics and persistence. |
| `intelligence/` | Session intelligence: optimisers, monitoring, recommendations, dose-response and scoring. |
| `analytics/` | Session analytics, metric categories and persistent analytics stores. |
| `reporting/` | Report generation and persistent report storage. |

#### Learning, history and community

| Package | Summary |
| --- | --- |
| `learn/` | Reference library behind the Learn views: astrology, sacred geometry, rhythms and statistics. |
| `content/` | Curated catalogues, playlists and structured lessons with progress tracking. |
| `atlas/` | Anatomical regions and landmarks for the body atlas. |
| `history/` | Owner-scoped compiled-session history, recovery and annotation contracts. |
| `inspection/` | Presentation-only projections of existing owner-scoped authorities. |
| `community/` | Community: shared protocols, group sessions, challenges and profiles. |
| `collab/` | Collaboration: channels, messages, presence; the ORM workspace serves the routes. |
| `collaboration/` | Namespace for collaborative sessions. |
| `rewards/` | Rewards: levels, achievements, skill trees, challenges, leaderboard and friendships. |
| `globalexp/` | Regional deployments, data residency and partner management. |
| `expansion/` | Clinical audio expansion engines and their compatibility adapters. |

#### Privacy, persistence and operations

| Package | Summary |
| --- | --- |
| `privacy/` | Privacy suite and cross-store data-subject rights authority. |
| `db/` | Database layer: SQLAlchemy ORM models and session factory. |
| `ops/` | Operational safeguards for production deployment and data protection. |
| `telemetry/` | Operational telemetry for the Fluctara backend. |
<!-- ecosystem:end domains -->

### 5.3 Persistence

```mermaid
flowchart TB
    subgraph files[Per-domain SQLite stores]
        auth[(auth.db<br/>accounts, tokens, MFA,<br/>passkeys, verification,<br/>security-notice outbox)]
        mail[(mail.db<br/>durable outbox)]
        bill[(billing)]
        rights[(rights)]
        claims[(claim lifecycle)]
        delivery[(delivery)]
        graph[(evidence graph)]
    end
    subgraph ormdb[ORM database]
        models[(SQLAlchemy models<br/>+ generic store)]
        alembic[Alembic migrations]
    end
    svc[Service] --> files
    svc --> ormdb
    alembic --> models
    ormdb -. parity tested .-> pg[(PostgreSQL / TimescaleDB)]
```

- **Per-domain SQLite stores** keep their own files, selected by
  `FLUCTARA_*_DB_PATH` variables, in WAL mode with busy timeouts. Security-relevant
  changes commit in one transaction with their consequences: an epoch rotation
  revokes refresh tokens, and a passkey deletion queues its security notice.
- **The ORM database** (`FLUCTARA_DB_URL` or `FLUCTARA_ORM_DB_PATH`) holds the
  relational domains through SQLAlchemy models. Engines that need no dedicated
  model use the generic store. Alembic owns the schema. A PostgreSQL/TimescaleDB
  job in CI replays the migrations and the parity suite.
- **Redis** is optional and only carries the WebSocket fan-out between processes.

### 5.4 Identity and security

| Concern | How it is done |
| --- | --- |
| Passwords | PBKDF2-HMAC-SHA256 with 600,000 iterations and a per-user salt; lockout guard |
| Sessions | HMAC-SHA256 signed access tokens; rotating refresh tokens with family reuse detection; HttpOnly cookies for the web app |
| Security epochs | one counter per account; changing a password, recovering an account or removing a factor rotates it and ends every older session and pending ceremony |
| Second factors | TOTP with replay protection; recovery codes |
| Passkeys | WebAuthn registration and sign-in, passkey-only accounts, verified-email recovery, native app origins; offline FIDO2 MDS3 attestation policy per tenant, refused with `503` when the tenant policy cannot be read |
| Abuse limits | per-address and global rate limits on authentication routes |
| Browser hardening | strict Content-Security-Policy with hashed inline scripts and Trusted Types, no framing, same-origin policies (set by Caddy and verified at release) |
| Supply chain | hash-pinned lockfiles, REUSE licensing, dependency and secret scanning in CI |

### 5.5 Privacy

- A cross-store **data-subject rights authority** (`fluctara.privacy`) exports and
  erases a person's data across every store. Erasure leaves an
  **account tombstone**, so old tokens stop working at once.
- **Health data** is the person's own record. Observations need a stated purpose
  and consent, and biometric use is a separate, revocable choice.
- **At-rest sealing** protects personal health data with a key that production
  must provide.
- **Differential privacy** primitives (`fluctara.dp`) back aggregate research
  outputs.
- Error tracking never sends personal data, and metrics carry only bounded,
  non-identifying labels.

See [PRIVACY.md](PRIVACY.md) and the
[record of processing activities](RECORD_OF_PROCESSING_ACTIVITIES.md).

### 5.6 Telemetry and operations

| Signal | Mechanism |
| --- | --- |
| Metrics | Prometheus registry served on loopback `/metrics`, when `FLUCTARA_METRICS_ENABLED=1`. It covers HTTP rate, errors and duration by route template, WebSocket connections and drops, export queue and workers, and database pool use and wait. Service-level objectives are in the operations manual. |
| Tracing | OpenTelemetry, off unless configured |
| Errors | Sentry, off unless a DSN is configured; never sends personal data |
| Health | liveness and readiness probes; readiness reports the background workers and, when configured, the Redis backplane |
| Operational control plane | durable signals and alerts (`fluctara.ops`) with privacy-minimised projections |
| Backups | `fluctara ops sqlite-backup` / `sqlite-verify-backup` / `sqlite-restore`, recovery bundles and drills |

## 6. Native engine

```mermaid
flowchart TB
    types[fluctara-types<br/>shared types and errors]
    dsp[fluctara-dsp-core<br/>no_std real-time kernels]
    subgraph engines[Engines]
        audio[fluctara-audio]
        signal[fluctara-signal]
        physics[fluctara-physics]
        ssgf[fluctara-ssgf]
        closedloop[fluctara-closedloop]
        protocols[fluctara-protocols]
        entrainment[fluctara-entrainment]
        evs[fluctara-evs]
        analytics[fluctara-analytics]
        others[core, consciousness,<br/>sc, onnx, llm]
    end
    subgraph bindings[Bindings]
        py[fluctara-python<br/>PyO3: fluctara_engine]
        wasm[fluctara-wasm<br/>browser DSP]
        host[fluctara-host-core<br/>C ABI + UniFFI]
    end
    types --> dsp --> engines
    types --> engines
    engines --> py
    engines --> wasm
    engines --> host
    py --> service[Python service]
    wasm --> browser[Web app worklets]
    host --> native[Desktop and mobile hosts]
```

The same DSP kernels serve all three bindings. Parity tests compare their output
bit for bit: the C host core, the UniFFI Python binding and the shipped WASM
must agree, and the browser's TypeScript DSP is checked against the native
engine. Real-time kernels allocate nothing and are `no_std`.

<!-- ecosystem:begin crates -->
| Crate | Description |
| --- | --- |
| `fluctara-types` | Shared types, errors, and configuration for Fluctara |
| `fluctara-dsp-core` | Allocation-free #![no_std] real-time audio DSP kernels — oscillators, biquads, K-weighting, coloured/velvet-pink noise, and de-click parameter ramps |
| `fluctara-audio` | Audio synthesis engine — binaural, isochronic, carriers, spatial mixing |
| `fluctara-physics` | SCPN physics — UPDE Kuramoto integrator, L16 closure, SEC functional |
| `fluctara-consciousness` | Consciousness gate — TCBO observer, PGBO engine |
| `fluctara-core` | Scoring engine, token gating, safety kernel |
| `fluctara-ssgf` | SSGF geometry engine — decoder, micro-cycle, spectral, costs, audio mapping |
| `fluctara-signal` | Signal processing — HRV analysis, EEG FFT, coherence, filters |
| `fluctara-sc` | Stochastic Computing engine for ultra-dense SCPN simulations |
| `fluctara-llm` | Local ONNX-based LLM engine for Arcane Sapience integration |
| `fluctara-onnx` | The one process-wide ONNX Runtime environment shared by the Fluctara engines |
| `fluctara-entrainment` | Protocol engine — brainwave targets, phase sequencing, adaptive transitions |
| `fluctara-closedloop` | Closed-loop controller — biometric→audio feedback, PID, prediction |
| `fluctara-evs` | Entrainment Verification Score — real-time composite EEG-audio correlation |
| `fluctara-protocols` | Protocol computation — PLL, breath analysis, IAF detection, phase-amplitude coupling |
| `fluctara-analytics` | Analytics computation — correlation, sensor fusion, UCB optimisation |
| `fluctara-python` | PyO3 bindings — exposes all Fluctara Rust crates to Python |
| `fluctara-wasm` | WebAssembly bindings for Fluctara DSP engine |
| `fluctara-worklet-wasm` | Minimal AudioWorklet WebAssembly bindings for Fluctara closed-loop DSP |
| `fluctara-host-core` | Versioned C-ABI and UniFFI native host core exposing Fluctara DSP, closed-loop, and signal engines for desktop and mobile hosts |
<!-- ecosystem:end crates -->

## 7. Web application

```mermaid
flowchart LR
    subgraph app[fluctara-app]
        routes[App routes<br/>src/app/*]
        components[Components<br/>src/components]
        lib[Domain libraries<br/>src/lib]
        locales[Locales]
    end
    subgraph runtime[Browser runtime]
        worklets[Audio worklets<br/>tonal, noise, ambient,<br/>closed loop, vagal,<br/>breath microphone, loopback]
        wasm[fluctara_wasm_bg.wasm]
        sw[Service worker]
        tt[Trusted Types policy]
    end
    routes --> components --> lib
    lib --> worklets
    worklets --> wasm
    lib --> sw
    routes --> tt
    lib -- fetch /api, /ws --> service[Python service]
```

- **Build.** `next build` with `output: "export"` produces a static `out/`
  directory. There is no Node server in production: Caddy serves the files and
  the versioned WASM runtime, and every inline script is pinned by a SHA-256
  hash in the CSP.
- **Audio.** Sessions run in AudioWorklets with the WASM engine. De-click ramps,
  a sensory-load governor and acoustic and visual dose accounting keep output
  within the plan's limits. Media Session, wake lock and interruption handling
  keep long sessions playing.
- **Sensors.** A sensor bus brings Web Bluetooth devices (heart-rate straps, ECG,
  EEG headbands) and the microphone (breath) into one stream. It feeds the
  closed-loop channel and the calibration flows.
- **Offline.** The service worker caches the app shell, and the offline vault
  keeps leased sessions playable without a network.
- **Quality.** Vitest suites per domain with coverage floors, Playwright
  end-to-end suites against a real backend, a bundle and resource budget gate,
  accessibility checks, and CSP verification at release.

## 8. Devices and biosignals

```mermaid
flowchart LR
    subgraph sources[Sources]
        ble[BLE devices<br/>heart rate, ECG, EEG]
        lsl[Lab Streaming Layer]
        bf[BrainFlow boards]
        mic[Microphone breath]
        files[Recorded files]
    end
    subgraph service[Service]
        catalogue[Device catalogue<br/>capability discovery]
        orchestrator[Connection orchestrator]
        qualification[Qualification registry<br/>device, measure, actuator]
        replay[Replay<br/>recorded streams as windows]
        normalisation[Normalisation<br/>quality-weighted control space]
        closedloop[Closed loop<br/>bounded adaptation]
        evidence[Evidence and history]
    end
    ble -- Web Bluetooth via the app --> normalisation
    ble -- native driver --> orchestrator
    lsl --> orchestrator
    bf --> orchestrator
    mic -- app --> normalisation
    files --> replay --> normalisation
    catalogue --> orchestrator --> normalisation
    qualification -. gates .-> closedloop
    normalisation --> closedloop --> evidence
```

Every stream is mapped into one quality-weighted control space before it may
steer anything. Devices, measures and actuators must be qualified before they
are admitted. Replay runs the same pipeline from recordings without hardware,
which is how the closed loop is tested.

## 9. Quality system

Tests: <!-- metric:python_test_files -->1,600+<!-- /metric --> Python test files with
<!-- metric:python_tests -->19,000+<!-- /metric --> tests, and
<!-- metric:rust_tests -->1,200+<!-- /metric --> Rust tests. Unit, integration
(real SQLite and PostgreSQL), end-to-end and cross-runtime parity suites run in
CI in timed parallel shards.

```mermaid
flowchart LR
    push[Push or pull request] --> ci[ci.yml coordinator]
    ci --> docs[Documentation]
    ci --> unit[Unit quality<br/>timed shards]
    ci --> integ[Integration runtime<br/>PostgreSQL, browsers]
    ci --> product[Product validation]
    ci --> static[Static analysis<br/>ruff, mypy --strict]
    ci --> ffi[Compiler and FFI<br/>Rust, WASM, C ABI]
    ci --> bundles[Experience bundles]
    ci --> security[Security scans]
    unit --> compatibility[Public Python compatibility matrix]
    weekly[Weekly schedule] --> canary[Public Dependency Canary]
    weekly --> defensive[Public Defensive Testing]
    weekly --> review[Public Dependency Review]
    weekly --> rustvalidation[Public Rust Validation]
    unit --> cov[Coverage evidence<br/>combined floors]
    integ --> cov
    ffi --> cov
    product --> cov
    cov --> gate{Required gate}
    docs --> gate
    static --> gate
    bundles --> gate
    security --> gate
```

<!-- ecosystem:begin workflows -->
| Workflow file | Name | Run by |
| --- | --- | --- |
| `ci-compiler-ffi.yml` | CI / Compiler and FFI | `ci.yml` |
| `ci-coverage-evidence.yml` | CI / Coverage Evidence | `ci.yml` |
| `ci-documentation.yml` | CI / Documentation | `ci.yml` |
| `ci-experience-bundles.yml` | CI / Experience bundles | `ci.yml` |
| `ci-integration-runtime.yml` | CI / Integration Runtime | `ci.yml` |
| `ci-product-validation.yml` | CI / Product Validation | `ci.yml` |
| `ci-security.yml` | CI / Security | `ci.yml` |
| `ci-static-analysis.yml` | CI / Static Analysis | `ci.yml` |
| `ci-unit-quality.yml` | CI / Unit Quality | `ci.yml` |
| `ci.yml` | CI | push and pull request (coordinator) |
| `defensive-testing.yml` | Defensive Testing | its own triggers |
| `dependency-canary.yml` | Dependency Canary | its own triggers |
| `dependency-review.yml` | Dependency Review | its own triggers |
| `image-security.yml` | Container Image Security | its own triggers |
| `manual.yml` | Publish Manual | its own triggers |
| `pages.yml` | Deploy Site | its own triggers |
| `release-packaging.yml` | Release packaging | its own triggers |
| `release-provenance.yml` | Release provenance | its own triggers |
| `release-signatures.yml` | Release signatures | its own triggers |
| `rust-validation.yml` | Rust Validation | its own triggers |
| `scorecard.yml` | Scorecard | its own triggers |
<!-- ecosystem:end workflows -->

The public Python compatibility matrix installs the locked CPython 3.14 and
3.15 profiles, exercises lowest direct dependencies and free-threaded native
calls, and covers Linux ARM64. The independently scheduled Dependency Canary
exercises the latest compatible dependencies and the next CPython prerelease. See the [local replay commands](CONTRIBUTING.md#python-compatibility-lanes).

The scheduled Defensive Testing workflow exercises compiler and decoder
properties and compares Python and Rust mutation scores with measured
baselines. See the [local commands](CONTRIBUTING.md#scheduled-defensive-testing).

The static workflow checks API compatibility against the Git base and
enforces import boundaries, measured Python complexity, and docstring floors.
The Rust API check runs in the public CI window.
See the [local quality commands](CONTRIBUTING.md#api-imports-and-quality-ratchets).

The scheduled Dependency Review workflow retains Python dependency and
unused-code reports and a Rust dependency report. Review findings with
the corresponding package or interface owner. [Local review commands](CONTRIBUTING.md#dependency-and-unused-code-reports)

The Scorecard workflow rates the default branch with [OpenSSF Scorecard](https://scorecard.dev)
after every push to `main` and weekly. The [public result](https://scorecard.dev/viewer/?uri=github.com/anulum/fluctara)
and the findings under code scanning come from the same run. The service accepts a
result only from a job without shell steps.

The Rust Validation workflow runs the pinned compiler matrix, native
sanitisers, Loom, Miri, Kani, Cargo Careful and workspace coverage.
[Local validation commands](CONTRIBUTING.md#scheduled-rust-validation)

Standing gates beyond the tests:

- `mypy --strict` over the whole tree, and ruff for lint and format.
- A combined coverage floor, plus 100 % groups for the custody-critical modules.
- The documentation audit (docstring ceilings that only go down) and the
  native-documentation gate for changed source files.
- `repo_metrics --check` and this document's inventory check.
- REUSE licensing, secret scanning, and Sphinx and MkDocs builds without warnings.

## 10. Release and deployment

```mermaid
flowchart LR
    main[Local main<br/>reviewed, landed units] --> push[Push]
    push --> ci{CI green?}
    ci -- no --> fix[Fix forward] --> push
    ci -- yes --> tag[Tag and release notes]
    tag --> release[deploy/release.sh<br/>ships the exact published tree]
    release --> update[deploy/update.sh on the host<br/>verify, back up, build,<br/>rehearse and apply migrations, restart]
    update --> server[Host<br/>Caddy + Uvicorn + mail timer]
    push --> pages[Pages workflow<br/>documentation site]
```

- **Backend.** A release is the exact tree of one published commit whose hosted
  CI run is green; the host keeps no Git checkout. `deploy/release.sh` ships
  that tree from the canonical checkout. On the host, `deploy/update.sh`
  verifies it, takes a verified SQLite backup, syncs and builds it, rehearses
  the Alembic migrations against a copy of the backup before applying them,
  and restarts the service. The API runs as a systemd service (Uvicorn on
  loopback), and a timer drains the mail outbox every minute.
  `deploy/container-start.sh` applies the migrations and starts the service in
  a container.
- **Web app.** The static export is published into the release directory that
  Caddy serves. The WASM engine ships under a content-hashed name next to the
  worklets that load it.
- **Edge.** Caddy terminates TLS and sets the security headers and the CSP. It
  serves the app and the media previews and reverse-proxies `/api/*` and `/ws/*`
  to the service on loopback.

## 11. Documentation map

| Document | What it answers |
| --- | --- |
| [README.md](README.md) | what Fluctara is and how to start |
| [ECOSYSTEM.md](ECOSYSTEM.md) | how the whole system fits together (this document) |
| [ARCHITECTURE.md](ARCHITECTURE.md) | the backend's internal design and decisions |
| [PIPELINE.md](PIPELINE.md) | the signal and audio pipeline |
| [VALIDATION.md](VALIDATION.md) | the evidence behind each claim |
| [PRIVACY.md](PRIVACY.md), [SECURITY.md](SECURITY.md) | data protection and vulnerability reporting |
| [CHANGELOG.md](CHANGELOG.md), [ROADMAP.md](ROADMAP.md) | what changed and what is planned |
| `docs/manual/` | the user and operator manual (MkDocs) |
| `docs/sphinx/` | the API and module reference (Sphinx) |
| the `fluctara-app` README and `ARCHITECTURE.md` | the web application in detail |

## 12. Keeping this document current

- Generated tables change through the tools only:
  `python tools/ecosystem_inventory.py --write` and
  `python tools/repo_metrics.py --write`. Their `--check` modes run in the unit
  suite.
- A new backend package must be placed in a domain in
  `tools/ecosystem_inventory.py` and described here before it lands. A removed
  package must leave both.
- A change to a diagram's subject (a new runtime, store, binding, channel, CI
  job or deployment step) updates the diagram and its prose in the same unit of
  work.
- Each release unit rereads this document against the release notes.
