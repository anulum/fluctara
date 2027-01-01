# Roadmap

> Last updated: 2027-01-02. Milestones list what each release delivered; current codebase counts are in
> the README status line, bound to `python tools/repo_metrics.py`.

## v0.1.0 — Foundation ✓

- 16-layer SCPN physics engine (Rust)
- Rust workspace: audio, physics, signal, EVS, SSGF, consciousness, closed-loop, protocols, analytics, stochastic computing, WASM, LLM
- FastAPI server with versioned REST and WebSocket routers
- Device catalogue of 30 types with BrainFlow, LSL and replay adapters (per-device integration status added 2026-09-15; four types connect locally, unqualified)
- Clinical outcome tracking (PHQ-9, GAD-7, ISI, FHIR R4)
- Python and Rust test suites behind a CI coverage gate
- Sphinx documentation
- OpenAPI contract generation (public Pages/spec publication held until launch)

## Delivered since the April snapshot (2026-04 → 2026-07)

- Database-backed persistence for the 16 formerly in-memory module stores —
  WebXR and Federated included, which closes the first v0.2.0 item early —
  plus session-scoped persistence for the adaptive-protocol and coach hot paths
  (54 persistent stores over 20 mapped tables)
- Exact Vietoris–Rips persistent homology, empirical IIT Φ, IIR HF-HRV
  extraction, full YIN/pYIN pitch detection, corrected Box–Muller sampling
- True Laplace and Gaussian differential-privacy mechanisms
- Live NOAA SWPC space-weather feed (opt-in, cached, labelled data source,
  simulator fallback — never fabricates a reading)
- Hardening: bandit medium+ CI gate, hash-locked CI dependency installs,
  token-scoped profile import and user-path isolation; password reset atomically
  revokes pending passkey-registration ceremonies

## v0.2.0 — Released 2026-07-21

Delivered:

- Observability: OpenTelemetry traces, Prometheus metrics, and a Sentry-compatible error sink
- Production transactional email
- Production PostgreSQL support for the ORM layer
- Redis-backed cross-worker WebSocket fan-out
- Embeddable biometric-regulation SDK with raw-EEG stream observation
- Performance benchmarks for every Rust crate that can carry one — 13 of 16.
  The WebAssembly and Python binding crates are `cdylib` only, so a Criterion
  benchmark cannot link against them, and the work they marshal lives in crates
  that are benchmarked; the ONNX crate has no inference to measure until the
  integration below lands. Coverage and results are recorded under
  `docs/manual/benchmarks/`, which the documentation build renders.

## v0.3.0 — Released 2026-12-03

A consolidation release:

- Production refuses to start without its PHI key; first-host setup provisions a protected key
- Readiness separate from liveness; loopback-only metrics; hardened container defaults
- Mutations stay correct with more than one process; service health is measured
- Research exports as validated BIDS-EEG v1.9.0 datasets
- Browser device adapters in the catalogue: Web Bluetooth (Polar H10, Muse, OpenBCI Ganglion, generic heart rate) and WebSerial/WebUSB (OpenBCI Cyton)
- The app: passkey-first sign-in, cross-origin isolation with the local closed-loop engine by default, strict hashed CSP with Trusted Types, WebHID haptics, sleep cue reactivation, English and Slovak catalogues
- fluctara.com: the sensory body map and listening previews

Carried forward from v0.2.0:

- MkDocs migration — the manual is converted, builds under `mkdocs build --strict`
  and is gated in CI; v0.4.0 publishes it with each release. Retiring the
  reStructuredText tree is not yet scheduled
- Auth hardening — browser passkey controls shipped in v0.3.0; OpenBao key storage
  is planned for v0.8.0
- ONNX local LLM integration (beyond stub) and NLI hallucination scoring — not yet scheduled

## v0.3.1 — Released 2026-12-06

A safety and multi-device release:

- A physiological safety supervisor on the closed-loop runtime: latched faults, a manual stop that really stops, a flight recorder with exportable, erasable flight records
- Several EEG headsets at once: each stream keeps its own sample rate, sliding window and EVS scorer, and concurrent headsets give one combined estimate per adaptation tick
- Explicit sample rates on the REST EEG and EVS routes and on `/ws/evs`; short or unusable signals are refused instead of mis-scored
- Device qualification on the bench: record, replay, evaluate and rank physical units; BrainFlow rows with cited units; LSL rich metadata and markers; Movesense HR2 and Flash
- Research exports in BIDS v1.11.1 with physiological, eye-tracking and HED annotations
- Error tracking on `sentry-sdk` 3 with explicit zero-PII data collection; webhook replay guards and passkey fixes
- The backend type-checks under mypy --strict with no suppressions, and the compiled engine ships a complete type stub; the combined coverage floor is 99.40 %
- fluctara.com: the `/sensory/` laboratory, atlas and device guide, and a public `/statistics/` page

## v0.3.2 — Released 2026-12-08

A sensors, privacy and verification release:

- Three serde_json advisories closed (RUSTSEC-2026-0649, -0650, -0659) by moving to 1.0.157; the WebAssembly engine is rebuilt with it
- Open Bluetooth decoders: greenTEG CORE and Cosinuss core temperature, and the Bluetooth SIG pulse oximeter, health thermometer, battery and device information profiles
- More research hardware: Polar Verity Sense optical PPG and PPI, the Polar H10 breathing surrogate, g.tec Unicorn Hybrid Black and Shimmer3 GSR+ through BrainFlow, research LSL profiles with bounded XML auto-mapping, surface EMG, Movella DOT motion, baropodometry, a 4-minute electrogastrography analysis and sweat microfluidics
- Privacy: the safety-flight export needs the biometric choice, every consent-gated socket gives the same refusal reason as REST, billing grants and passkey recovery handoffs fall under the privacy rights, and e-mail verification tokens are consumed atomically
- Each closed-loop EEG stream keeps its own sample rate through artefact conditioning
- End-to-end chains for account lifecycle, listening sessions, biometric consent and purchase-to-download run against disposable real backends
- Rust 1.100.1 for CI, the container and the WebAssembly engine, rebuilt reproducibly
- fluctara.com: language editions, share images and release discovery checks

## v0.3.3 — Released 2026-12-09

A privacy, correctness and repository-hygiene release:

- A minimised proof of each consent decision outlives an account erasure for three years, as consent evidence requires
- Immersive noise generates every colour it lists and makes no health claims; the parameter validator agrees with the generators
- The unused in-memory data collector is retired; SQLite paths with URL delimiters work in operator tools and tests
- Coverage floor 99.87 %, with a unit-lane gate; six more packages fully documented
- Linters in CI and pre-commit: hadolint, OSV-Scanner, typos, yamllint, pymarkdown and taplo, plus a Conventional Commits subject check
- Repository metadata (codemeta, Security Insights, maintainers) and an `llms.txt` for the manual

## v0.4.0 — Released 2026-12-22

A sensory atlas, privacy and verification release:

- The sensory atlas: the body map in two and three dimensions, a comparison of devices, reference sections and nerves, landmark cohorts and local scan geometry, with an offline viewer
- Double-blind personal studies of a beat against a matched sham, with a sealed allocation that is revealed with its nonce at the end
- Calibration profiles for 17 tactile transducers and a limiter for the vibration dose
- Privacy: biometric choices for more analyses, a separate purpose for cognitive results, and a notice version for each purpose
- Python 3.14 in production and 3.15 as the next version, wheels for the free-threaded build, and declared units on the numeric API fields
- Deployment: a restore point made with the service stopped, a way back to the previous release, and a move to a newer Python beside the running service
- Verification: Lean proofs of the mix peak rule and the coupling potential, continuous fuzzing, property tests, mutation testing of the safety modules, and a combined coverage floor of 99.95 %
- Supply chain: base images and installers pinned by digest, CodeQL, Semgrep and dependency review in CI, OpenSSF Scorecard, and release evidence as an RO-Crate
- The manual of each release at `fluctara.com/manual/`

## v0.4.1 — Released 2026-12-22

- Signed Python packages: the signing job of v0.4.0 had stopped, so that tag has none
- Combined coverage floor 100.00 % of the Python statements and branches

## v0.4.2 — Released 2026-12-23

- Privacy: no reading outlives a withdrawal, in session recordings, tracker reports and an interrupted cleanup
- Human Holonomic Atlas: the two reference bodies first, a card for each of 31 structures, links to and from the 3D body
- Account time zone in goals, sleep protocols, protocol tuning and adaptive learning

## v0.5.0 — Released 2026-12-28

- Memberships: the server checks the plan of every paid tool, a cancelled plan stays until its paid end, a higher plan replaces the present one
- Purchases: a withdrawal form without an account, terms of sale with every reason for a refund, the time of the first download
- Health accounts: Google Health, Oura, WHOOP, Withings and Polar AccessLink, each under its own consent
- Devices: local adapters for Muse 2016, FreeEEG, IronBCI, Enophone, BrainBit, Callibri, Mentalab Explore, NeuroPawn Knight and the Ganglion over Bluetooth, all still to be verified on hardware
- Human Holonomic Atlas: 39 structures in the whole-body sections, replay of landmark cohorts, comparison of CT masks

## v0.5.1 — Released 2026-12-30

- Connections: one wrong frame no longer ends a socket, a stalled tab no longer holds up the others, and a busy database holds up only the client that asked
- Accounts: a sign-in that somebody locked from outside no longer keeps the signed-in owner from changing the address, a passkey or the second factor
- Devices: a guide for each model with its connection, account, terms and regions; every sample time of a BrainFlow block is checked
- Human Holonomic Atlas and Sensory map: front and back relief, both reference bodies at one scale, structures highlighted by their name

## v0.5.2 — Released 2026-12-31

- Security: passkey answers are read without the shared references of CBOR
- Memory: a limit for the records and sessions that an account keeps in the server process
- Built-in dashboard: its controls work under the policy of the page, by keyboard and on narrow screens
- Website: nine more languages, with safety and consent texts in English until they are reviewed
- Recommendations: an optional, uncalibrated estimate of the session score for a planned duration

## v0.5.3 — Released 2026-12-31

- Requests: the layers around every request pass it on without a task of their own
- Limits: live channels, simulated devices, rendered streams and several lists in requests have an upper bound
- Sky: DE440s and the other JPL files without the centre of Mars serve, and the status route names the file
- Local models: loaded from memory after their size, digest and structure were checked
- Privacy: the policy names the mail provider and the seller, in ten languages

## v0.5.4 — Released 2027-01-01

- Sleep: the engine holds slow-wave cues behind a gate, also for native hosts, and starts the minute of deep sleep again after an EEG gap of more than two seconds
- Sensors: an invalid sample or channel switches off only itself and reaches no score
- Data: notifications, room messages and research exports hold only finite numbers
- Built-in dashboard: logout ends the session, text is shown as stored, and certification, analytics and the phase ring show what the service measured
- Manuals: both name only routes that the service has, and build without the publishers' servers

## v0.5.5 — Released 2027-01-02

- Privacy: a paused or expired biometric choice hides the saved readings, baselines and scores of the monitors and the effectiveness routes, and a change during a request discards its result
- Recovery: drills compare the restored records with the current rights journal, and SQLite backups read all files at one point in time
- Membership: a trial at Polar brings listening time and offline access until it ends
- Operations: film, upload and rehearsal commands stop after a time limit, and servers that start together take turns with schema upgrades
- Manuals: code is easier to read, and wide tables and long paths stay within reach on narrow screens

## Next

- v0.6.0: a personal portal with a page for today, a journal, courses, a practice plan and the
  Cosmos view; rooms for two people; a first session within a minute, without an account
- v0.7.0: TimescaleDB support for biometric time-series; native iOS/Android SDK and client; lights
  and home automation, spatial sound and a plugin for audio workstations
- v0.8.0: FHIR R4 interoperability testing

---

© 1996–2026 Miroslav Šotek. All rights reserved.
