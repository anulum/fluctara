# Fluctara

<p align="center">
  <img src="docs/assets/fluctara_repo_header.png" width="1280" alt="Fluctara waveform header — Universal Stochastic Computing Flux">
</p>

[![CI](https://github.com/anulum/fluctara/actions/workflows/ci.yml/badge.svg)](https://github.com/anulum/fluctara/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-0.3.2-blue)](https://github.com/anulum/fluctara/releases)
[![Docs](https://img.shields.io/badge/docs-manual-blue)](docs/manual/index.md)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/downloads/)
[![Rust](https://img.shields.io/badge/engine-Rust-orange)](https://www.rust-lang.org/)
[![GitHub Sponsors](https://img.shields.io/badge/GitHub%20Sponsors-anulum-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/anulum)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-anulum-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/anulum)


> **Active development.** The Rust audio engine (<!-- metric:rust_crates -->20<!-- /metric --> crates, <!-- metric:rust_tests -->1,100+<!-- /metric --> tests), SCPN physics bridge, closed-loop control pipeline, and the API layer (<!-- metric:rest_operations -->2,300+<!-- /metric --> REST operations across <!-- metric:rest_routers -->200+<!-- /metric --> routers, <!-- metric:ws_endpoints -->24<!-- /metric --> WebSocket endpoints) serve the Next.js web platform in production at app.fluctara.com and are available for local development and testing. Clinical validation, production hardening, and real-device integration testing are ongoing, and the public API may still change.

**Version:** 0.3.2
**Status:** <!-- metric:python_tests -->16,000+<!-- /metric --> Python + <!-- metric:rust_tests -->1,100+<!-- /metric --> Rust test functions | <!-- metric:rust_crates -->20<!-- /metric --> Rust crates | <!-- metric:python_modules -->1,200+<!-- /metric --> Python modules across <!-- metric:python_packages -->110+<!-- /metric --> packages | <!-- metric:rest_routers -->200+<!-- /metric --> REST routers + <!-- metric:ws_routers -->14<!-- /metric --> WebSocket routers | <!-- metric:sphinx_pages -->130+<!-- /metric --> Sphinx documentation pages | <!-- metric:device_types -->39<!-- /metric --> catalogued device types (<!-- metric:device_adapters_unqualified -->17<!-- /metric --> with an unqualified local adapter)

_Marked counts in this document are measured by `python tools/repo_metrics.py --write`; `--check` and a unit test fail when one drifts. Counts of 100 or more are lower bounds at two significant digits._

## What is Fluctara?

Most audio-entrainment tools play a fixed frequency from a look-up table and assume the brain follows. Fluctara takes the opposite approach: it **computes** the stimulus from a dynamical model, then **measures** whether the brain actually responded and **adapts** the protocol to the individual in real time.

Three ideas set it apart:

1. **Physics-first, not frequency tables.** Protocols are derived from a 16-layer coupled-oscillator model (SCPN — Self-Consistent Phenomenological Network) integrated with a stochastic solver, not from a hard-coded list of "10 Hz = relaxation" mappings.
2. **Measured, not assumed.** The EVS (Evoked Vibrational State) engine scores each session from the spectral response of the biometric signal, so entrainment depth is a number you can track — not a marketing claim.
3. **Closed-loop, not open-loop.** Real-time EEG / HRV / fNIRS feedback drives a PID controller that adjusts frequency, intensity, and modality within clinically safe bounds, so the session responds to the person rather than a fixed timer.

Everything numerically heavy runs in Rust (<!-- metric:rust_crates -->20<!-- /metric --> crates); Python/FastAPI orchestrates it and exposes it as a versioned HTTP + WebSocket API. You can use Fluctara as a **library** (generate audio in-process), an **embeddable SDK** (`fluctara.embed` — run the closed loop with no server), or a **service** (the full REST/WebSocket backend).

## Who it's for

- **Neurotech & digital-health product teams** who need a physics-grounded entrainment backend instead of building oscillator maths, DSP, and device plumbing from scratch.
- **Researchers** in sleep, attention, HRV/autonomic regulation, and consciousness science who want reproducible, parameterised protocols with per-session outcome data and FHIR-ready clinical instruments (PHQ-9, GAD-7, ISI).
- **Device & wearable makers** who want a ready adapter layer (a catalogue of <!-- metric:device_types -->39<!-- /metric --> device types across EEG, HR, fNIRS and metabolic sensors, each connection path with its status; 12 have implemented adapters and none is hardware-qualified yet) feeding a closed-loop engine.
- **Application developers** building sleep, focus, meditation, or biofeedback products on a documented API rather than a black-box audio file.

## What you can build

| Use case | How Fluctara supports it |
|----------|--------------------------|
| **Sleep & circadian apps** | Delta-band slow-wave induction with closed-loop depth tracking; circadian phase alignment; sleep-debt and chronotype models. |
| **Focus & performance** | Beta/gamma protocols with EVS confirming cortical frequency locking in real time; individualised-alpha-frequency (IAF) relative targeting. |
| **Clinical & translational research** | Parameterised protocols + PHQ-9/GAD-7/ISI outcome tracking, adverse-event capture, FHIR R4 export, dose-response and washout modelling. |
| **Closed-loop neurofeedback** | Live EEG/HRV/fNIRS → PID adaptation of the stimulus, with EVS as the feedback signal. |
| **Meditation & wellbeing** | Theta/alpha protocols with progressive depth curves and session-over-session personalisation. |
| **Group & social sessions** | Multi-participant WebSocket rooms with shared state and cross-worker fan-out. |

Fluctara is a **research-grade engine and API**, not a cleared medical device — see the [Disclaimer](#disclaimer). It sits in the neurotech / digital-therapeutics / wellness-audio space as the computational and physiological-feedback layer other products build on.

## Feature Highlights

| Capability | Detail |
|-----------|--------|
| **SCPN Physics** | 16-layer coupled oscillator model, Euler-Maruyama stochastic integrator (UPDE), phase-amplitude coupling |
| **Audio Synthesis** | Binaural beats, isochronic tones, spatial audio, noise generators — all in Rust |
| **Closed-Loop Control** | Real-time PID feedback from EEG/HRV/fNIRS to entrainment parameters |
| **Clinical Protocols** | PHQ-9, GAD-7, ISI outcome tracking, FHIR R4 export, CPT code assignment |
| **EVS Scoring** | Evoked Vibrational State — composite entrainment depth metric from spectral analysis |
| **Devices** | Catalogue of <!-- metric:device_types -->39<!-- /metric --> device types with the status and requirement of every connection path; 12 have implemented adapters (BrainFlow, Web Bluetooth, WebSerial/WebUSB or LSL), none hardware-qualified yet; the rest are not integrated |
| **Rust Engine** | <!-- metric:rust_crates -->20<!-- /metric --> crates: audio synthesis, SCPN physics, signal processing, closed-loop, EVS, SSGF, consciousness metrics, stochastic computing, WASM, LLM |
| **API Surface** | <!-- metric:rest_routers -->200+<!-- /metric --> REST routers, <!-- metric:ws_routers -->14<!-- /metric --> WebSocket routers, Pydantic request/response models |
| **ORM Layer** | 54 persistent domain stores over 20 SQLAlchemy models, Alembic migrations, repository pattern |
| **Test Coverage** | <!-- metric:total_tests -->18,000+<!-- /metric --> test functions (<!-- metric:python_tests -->16,000+<!-- /metric --> Python + <!-- metric:rust_tests -->1,100+<!-- /metric --> Rust), <!-- metric:coverage_floor -->99.87 %<!-- /metric --> combined coverage floor in CI |
| **Feature Reference (27)** | Heun integrator, Welch PSD, sample/permutation entropy, DFA, 1/f slope, chirped beats, ISO 226, stochastic resonance, PLV, RSA, artifact classifier, heart-brain coherence, IAF-relative, closed-loop PID, sigmoid, adverse events, ultradian BRAC, dose-response, washout, reproducibility, polyvagal, sleep debt, neural efficiency, Discovery Engine, Session Context |

## Architecture

The whole system is mapped in [ECOSYSTEM.md](ECOSYSTEM.md): repositories and runtimes, request and
session paths, every backend domain, the native engine and its bindings, the web app, devices, quality
gates and release. The diagram below shows the Rust workspace.

```mermaid
graph TD
    subgraph "Rust Workspace (fluctara-rs/) — All Computation"
        A[fluctara-types] --> B[fluctara-core]
        B --> C[fluctara-physics<br/>UPDE Solver · CGP Orbital]
        B --> D[fluctara-signal<br/>FFT · EDF+ · Voice Analysis]
        B --> E[fluctara-audio<br/>Binaural · Isochronic · Cymatics]
        C --> F[fluctara-entrainment<br/>Phase Sequencing · 6 Protocols]
        D --> G[fluctara-evs<br/>EVS Scoring Engine]
        C --> H[fluctara-ssgf<br/>Micro/Macro Cycle Engine]
        C --> I[fluctara-consciousness<br/>PGBO · TCBO Metrics]
        G --> J[fluctara-closedloop<br/>PID · Adaptation · State]
        F --> J
        B --> K[fluctara-protocols<br/>PLL · IAF · PAC · Breath]
        B --> L[fluctara-analytics<br/>Correlation · Sensor Fusion]
        B --> R[fluctara-sc<br/>Stochastic Computing · Bipolar]
        B --> S[fluctara-llm<br/>ONNX LLM · Cognitive Coach]
        J --> T[fluctara-wasm<br/>Browser Entrainment · wasm-bindgen]
    end

    subgraph "PyO3 Bridge"
        J --> M[fluctara-python<br/>Rust → Python FFI via maturin]
    end

    subgraph "Python Package (src/fluctara/) — Orchestration"
        M --> N[FastAPI Server<br/>REST + WebSocket API]
        N --> O[54 Persistent Stores<br/>ORM-backed · In-memory fallback]
        N --> P[Device Catalogue<br/>30 types · 4 local BrainFlow adapters]
        N --> Q[Clinical Stack<br/>PHQ-9 · GAD-7 · FHIR R4]
    end

    style C fill:#b5651d,color:#fff
    style E fill:#2d6a4f,color:#fff
    style J fill:#1a237e,color:#fff
    style N fill:#4a148c,color:#fff
```

### Module Tiers

| Tier | Contents | Notes |
|------|----------|-------|
| **Rust Crates** (16) | Audio synthesis, SCPN physics, signal processing, closed-loop control, EVS, SSGF, consciousness metrics, protocols, analytics, stochastic computing, WASM, LLM | All computation. PyO3 bindings via `fluctara-python`. |
| **Python Core** (<!-- metric:python_modules -->1,200+<!-- /metric --> modules across <!-- metric:python_packages -->110+<!-- /metric --> packages) | FastAPI server, ORM engines, device adapters, clinical stack, intelligence layer | Orchestration only. Defers all heavy math to Rust. |
| **API Layer** | <!-- metric:rest_routers -->200+<!-- /metric --> REST routers, <!-- metric:ws_routers -->14<!-- /metric --> WebSocket routers | Versioned under `/api/v1/`. Pydantic models. |
| **Database** | SQLAlchemy ORM, Alembic migrations, repository pattern | 20 models, lazy imports, deferred startup. |

### Rust Crates

| Crate | Purpose | Key Algorithms |
|-------|---------|----------------|
| `fluctara-types` | Shared types, error definitions | — |
| `fluctara-core` | Data structures, Bayesian optimiser, session predictor | UCB optimisation, linear gradient models |
| `fluctara-physics` | UPDE solver, CGP orbital mechanics | Euler-Maruyama stochastic integration, planetary frequency octave reduction |
| `fluctara-signal` | DSP pipeline | FFT, cross-correlation, EDF+ binary writer, voice analysis (pitch, jitter, shimmer, HNR) |
| `fluctara-audio` | Waveform synthesis | Binaural beats, isochronic tones, Chladni/Faraday cymatics, noise generators, spatial audio |
| `fluctara-entrainment` | Protocol engine | 6 protocol definitions, phase sequencing, target state management |
| `fluctara-evs` | Entrainment scoring | Composite EVS metric from spectral band powers |
| `fluctara-ssgf` | Spectral sampling | Micro/macro cycle engine, spectral bridging, decoder, cost functions |
| `fluctara-consciousness` | Consciousness metrics | Phase-gradient binding operator (PGBO), topological complexity (TCBO) |
| `fluctara-closedloop` | Feedback control | PID controller, adaptation mapper, state machine |
| `fluctara-protocols` | Signal analysis protocols | Phase-lock loop, IAF detection, phase-amplitude coupling, HRV coherence |
| `fluctara-analytics` | Data analysis | Cross-correlation, time-lagged analysis, confidence-weighted sensor fusion |
| `fluctara-sc` | Stochastic computing engine | Bipolar encoding, chaos-modulated generators, ultra-dense SCPN |
| `fluctara-wasm` | WebAssembly bindings | Browser-side entrainment via wasm-bindgen |
| `fluctara-llm` | Generative AI integration | ONNX local LLM, cognitive coach backend |
| `fluctara-python` | FFI bridge | PyO3 bindings exposing all crates to Python |

## Quick Start

### Requirements

- Python 3.11+
- Rust toolchain (optional — Python fallbacks exist for all Rust modules)

### Install

```bash
git clone https://github.com/anulum/fluctara.git
cd fluctara

# Install Python package with all dependencies
pip install -e ".[all,dev]"

# Build the Rust extension (optional, recommended for production)
maturin develop --release --locked -m fluctara-rs/crates/fluctara-python/Cargo.toml

# Verify setup
make preflight
```

### Run the API Server

```bash
fluctara serve
# or
uvicorn fluctara.server:app --reload
```

API docs at `http://localhost:8000/docs` (Swagger UI) and `http://localhost:8000/redoc` (ReDoc).

### CLI

```bash
fluctara generate --protocol deep_focus --duration 20m -o session.wav
fluctara evs --input eeg_data.csv
fluctara health
```

### Run Tests

```bash
# Full Python suite
pytest

# Rust tests
cd fluctara-rs && cargo test --all

# Everything with coverage
make test-all
```

### Examples

Runnable examples live in [`examples/`](examples/):

- [`examples/notebooks/quickstart.ipynb`](examples/notebooks/quickstart.ipynb) — an end-to-end walkthrough: **compute** a binaural protocol, **close the loop** on biometric feedback, and **measure** entrainment from a raw EEG stream.
- [`examples/quickstart.py`](examples/quickstart.py) — generate a 30-second binaural WAV in a few lines.
- [`examples/audio_generation.py`](examples/audio_generation.py), [`examples/session_management.py`](examples/session_management.py) — audio and session APIs.

## Docker

The container supports self-hosting and development. The managed FLUCTARA service runs under systemd
behind Caddy and is released with `deploy/release.sh`. The image installs the application in editable mode,
installs dependencies from the hash-pinned runtime lock (`docs/trust/sbom/requirements-runtime-py3.12.txt`),
and builds the native engine for CPython 3.12 from `fluctara-rs/Cargo.lock`. The build checks that the engine
imports. The container migrates the database before serving, stores application data under `/data`, keeps mail
in the local sink by default, and includes FFmpeg for Studio exports.

The default Compose file starts in production mode and publishes port 8000 on loopback. Set the secrets
and WebAuthn origin in a protected environment file as described in the
[container deployment instructions](deploy/README.md#container-deployment).

```bash
docker compose --env-file /path/to/protected.env up --build
```

For local development, use the explicit override with a disposable auth secret in the local environment file.
The override uses a separate data volume.

```bash
docker compose --env-file /path/to/local-dev.env -f docker-compose.yml -f docker-compose.dev.yml up --build
```

CI checks the Rust, Python and maturin pins through `tools/check_environment_alignment.py` and the image
configuration through `tests/unit/test_container_image.py`. The 2026-11-21 qualification built `92b6a867`,
checked database health, rendered a binaural WAV of the declared length with the native engine, and
verified that the same endpoint rejected an anonymous request. Repeat the image qualification from
a clean checkout before a release.

## Devices

`GET /api/v1/devices/catalog` lists <!-- metric:device_types -->39<!-- /metric --> device types. Each entry names every path by which the device's data could reach FLUCTARA, that path's status, and what it still needs. No device is hardware-qualified.

| Status | Devices |
|--------|---------|
| **Adapter implemented, unqualified** | OpenBCI Cyton and Cyton+Daisy (BrainFlow, WebSerial, WebUSB), OpenBCI Ganglion, Muse 2 and Muse S (BrainFlow, Web Bluetooth), Neurosity Crown and EmotiBit (BrainFlow), Polar H10, Movesense HR2 and Flash, and generic Bluetooth heart rate (Web Bluetooth), Lab Streaming Layer streams |
| **Simulated** (generated in the server for testing) | Synthetic EEG, Synthetic Heart Rate |
| **Not integrated** | Emotiv EPOC X and Insight, FocusCalm, Mendi, Polar Verity Sense, Oura, WHOOP, Fitbit, Garmin, Samsung Health, Huawei Health, Apple Watch, Withings, Eight Sleep, Terra, HeartMath, Spire, Lief, Apollo Neuro, Dexcom, FreeStyle Libre |

A device that cannot be connected is refused with its requirement; nothing falls back to generated data. Browser adapters run in Chromium browsers (Web Bluetooth, WebSerial, WebUSB); Safari, iOS and Firefox need a local installation. Vendor cloud clients are planned and need developer applications registered by the operator. See [Devices & Hardware Integration](docs/manual/api/devices.md).

## Key Concepts

**SCPN** — Self-Consistent Phenomenological Network. A 16-layer coupled oscillator framework that models neural synchronization dynamics. The Unified Phase Dynamics Equation (UPDE) governs layer evolution using Euler-Maruyama stochastic integration. Each layer represents a distinct timescale of neural oscillation, from fast gamma (~40 Hz) through slow delta (~1 Hz) to ultra-slow circadian rhythms.

**EVS** — Evoked Vibrational State. A composite metric derived from spectral analysis of neural/biometric signals that quantifies entrainment depth. Computed from alpha power, phase coherence, and cross-frequency coupling. The EVS engine runs in Rust for real-time scoring during active sessions.

**SSGF** — Spectral Sampling Gradient Field, an experimental compiled 16-layer phase/topology model. Account-owned REST geometry and independent connection-owned WebSocket geometry preserve native log/audio projections, with finite parameters, at most 100 outer cycles per request and 200 per geometry session. The authenticated app Geometry lab adds complete English/Slovak controls, observed native history, separate REST/socket lifetimes and private JSON downloads. Saved controls use sealed account storage; native geometry stays transient. The legacy panel remains available under the existing CSP. Outputs are simulation observables/audio intent, without a biological-effect qualification. See the [Geometry lab guide](docs/manual/userguide/ssgf-workspace.md) and [parameters, protocol and lifetime](docs/manual/theory/ssgf.md).

**Closed-Loop Control** — Real-time PID feedback from biometric sensors to entrainment parameters. The adaptation mapper translates EVS scores into protocol adjustments (frequency, intensity, modality mix) within clinically safe bounds.

**CGP** — Cosmic Geometry Protocol. Orbital mechanics computations for planetary frequency derivation, implemented in Rust with sub-arcsecond precision.

## Test Suite

<!-- metric:total_tests -->18,000+<!-- /metric --> test functions across two languages:

| Layer | At least | Framework |
|-------|------:|-----------|
| Rust (`#[test]` functions) | <!-- metric:rust_tests -->1,100+<!-- /metric --> | `cargo test` |
| Python unit tests | <!-- metric:python_tests_unit -->9,500+<!-- /metric --> | pytest |
| Python integration | <!-- metric:python_tests_integration -->7,200+<!-- /metric --> | pytest |
| Python e2e | <!-- metric:python_tests_e2e -->190+<!-- /metric --> | pytest (+ Playwright browser smoke; self-skips without it) |
| Python, other (top-level and support modules) | <!-- metric:python_tests_other -->12<!-- /metric --> | pytest |
| **Total** | **<!-- metric:total_tests -->18,000+<!-- /metric -->** | |

Counts are `def test_` definitions (the `tools/repo_metrics.py` method); pytest
collects more instances because many are parametrised.

CI runs the unit + integration suite as a plain full-suite pass on Python 3.11
and 3.13, and on 3.12 as an eight-way sharded coverage run whose partials are
combined and gated at <!-- metric:coverage_floor -->99.87 %<!-- /metric -->; the whole suite runs once more on 3.12 against the
maturin-built Rust extension, and Rust (fmt, clippy, test) on every push.

The Python test extra installs HTTPX2 for Starlette's `TestClient`. To run the
optional SCPN comparison CLI outside a development installation, install
`fluctara[all,parity]` and run `python -m fluctara.parity.scpn_slice --help`.
If `--standalone-python` selects another environment, install the comparison
application and its own `TestClient` dependencies there.

## Documentation

99 pages (98 topic pages below, plus the root index) organised by topic:

| Section | Pages | Covers |
|---------|------:|--------|
| Getting Started | 4 | Overview, installation, quickstart, first session |
| Theory & Science | 7 | SCPN, clinical protocols, EVS, SSGF, consciousness gates, audio synthesis, feature reference |
| Architecture | 7 | Overview, Rust crates, Python packages, database, middleware, lazy registry, native documentation |
| API Reference | 57 | REST and WebSocket routers, with the contracts rendered from their own source |
| User Guides | 4 | CLI, configuration, devices, protocols |
| Operations | 8 | Fulfilment, delivery, storefront, evidence migration, observability, reliability ledger, disaster recovery, audio-routing calibration |
| Tutorials | 4 | Binaural session, closed-loop, clinical protocol, SCPN exploration |
| Performance | 7 | Coverage, startup, audio generation, protocol engine, consciousness gate, closed-loop, contract types |

Build the manual: `pip install -e ".[docs]" && mkdocs build --strict`, or `mkdocs serve` to
read it locally. The build is gated in CI, so an unresolved cross-reference or a page missing
from the navigation fails rather than reaching a reader.

The `docs/sphinx/` reStructuredText tree these pages were converted from is retained and
built in CI with every warning as an error (`python -m sphinx -W --keep-going -b html
docs/sphinx build/sphinx`, pinned by `requirements-ci-sphinx-py3.12.txt`).

## API Overview

REST endpoints under `/api/v1/` across <!-- metric:rest_routers -->200+<!-- /metric --> routers (<!-- metric:rest_operations -->2,300+<!-- /metric --> operations). Key domains (approximate, representative sample):

| Domain | Endpoints | Purpose |
|--------|----------:|---------|
| Audio | ~20 | Generate, stream, configure entrainment audio |
| Biometrics | ~15 | Ingest and query biometric data from devices |
| Entrainment | ~18 | Protocol CRUD, session management, phase tracking |
| EVS | ~12 | EVS scoring, baseline calibration, history |
| SCPN | ~15 | Live physics bridge, state inspection, parameter tuning |
| Clinical | ~25 | Outcome tracking (PHQ-9, GAD-7, ISI), FHIR R4, reports |
| Devices | ~20 | Device catalog, connection management, data streams |
| Sessions | ~15 | Session persistence, replay, debrief |
| Intelligence | ~30 | Analytics, recommendations, monitoring, predictions |
| Community | ~25 | Group sessions, challenges, gamification |
| Enterprise | ~40 | Multi-tenant, marketplace, SDK, federated learning |

<!-- metric:ws_routers -->14<!-- /metric --> WebSocket routers (<!-- metric:ws_endpoints -->24<!-- /metric --> endpoints): `/ws/scpn`, `/ws/entrainment`, `/ws/evs`, `/ws/ssgf`, `/ws/devices`, `/ws/closedloop`, `/ws/orchestrator`, `/ws/auth`, `/ws/breath-pacer`, `/ws/cymatics`, `/ws/group-session`, `/ws/lazarus`, `/ws/notifications`, `/ws/vibrana`

Health check: `GET /health`

## CI/CD

| Job | What it checks |
|-----|---------------|
| `host-core`, `native-wheels` | build the host-core artifacts once and one native renderer wheel per Python ABI; plan each lane's shards from recorded module durations (eight per interpreter leg, fourteen for coverage) and verify the matrices |
| `python (3.11/3.13, 0–7)` | plain full-suite pass (no coverage), eight duration-balanced module shards per interpreter |
| `python-gates` | exact-coverage gates of the catalogue, figure sweep (its seven test modules in parallel traced processes), paid audiovisual, paid-asset, recovery and non-compliant-files tooling (3.11) |
| `coverage (0–13)` | full suite on 3.12, fourteen duration-balanced module shards, each writing a partial coverage file |
| `shard-timings`, `rust-shard-timings` | record each module's duration from the shards' JUnit reports; a push to main saves them for the next plan |
| `coverage-gate` | holds the union of the fourteen unit shards (the suite `make coverage` runs) to a 99.73 % floor, combines them with the runtime lanes, enforces the <!-- metric:coverage_floor -->99.87 %<!-- /metric --> coverage floor on the union and keeps the combined report as JSON for the list of files still short of 100 % |
| `native-runtime` | builds the Rust extension wheel and host-core artifacts once and plans the eight Rust-path shards from recorded module durations |
| `python-with-rust` | compiled-path gates and the Rust-runtime coverage artifact, on the shared extension |
| `python-with-rust-suite (0–7)` | full suite against the shared Rust extension, eight duration-balanced module shards |
| `rust` | cargo fmt, cargo clippy (zero-warnings), cargo test |
| `mypy` | strict type checking |
| `security-python` | pip-audit dependency scan, bandit medium+ gate |
| `security-rust` | cargo-audit dependency scan |
| `secret-scan` | gitleaks whole-history secret scan with a planted-secret negative control |
| `pages` | OpenAPI spec generation, GitHub Pages deploy |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, commit conventions, and the preflight checklist.

## License

GNU Affero General Public License v3.0 ([AGPL-3.0-or-later](LICENSE)).

Commercial licensing available for proprietary use, OEM embedding, and closed-source derivatives.
Contact: protoscience@anulum.li | www.anulum.li

## Citation

```bibtex
@software{fluctara,
  author = {Sotek, Miroslav},
  title = {Fluctara: Rust-First SCPN Audio Engine},
  year = {2026},
  url = {https://github.com/anulum/fluctara},
  license = {AGPL-3.0-or-later}
}
```

See [CITATION.cff](CITATION.cff) for the machine-readable format.

## Disclaimer

Fluctara is a research tool and audio engine. It is **not** FDA-cleared, CE-marked, or intended to diagnose, treat, or prevent any medical condition. Clinical outcome tracking features (PHQ-9, GAD-7, ISI) are for research data collection only. Always consult qualified healthcare professionals for medical decisions.

---

<p align="center">
  <a href="https://www.anulum.li">
    <img src="docs/assets/anulum_logo_company.jpg" height="70" alt="ANULUM">
  </a>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://www.anulum.li">
    <img src="docs/assets/fortis_studio_logo.jpg" height="70" alt="Fortis Studio">
  </a>
  <br>
  <em>Developed by <a href="https://www.anulum.li">ANULUM</a> / Fortis Studio</em>
  <br>
  © 1996–2026 Miroslav Šotek. All rights reserved. |
  <a href="https://orcid.org/0009-0009-3560-0851">ORCID: 0009-0009-3560-0851</a>
</p>

## Text and data mining reservation

The rightsholder, Miroslav Šotek (ANULUM), expressly reserves the use of the
works in this repository for text and data mining, including the collection of
this content for, and its use in, training, fine-tuning or evaluating machine
learning and artificial intelligence models, in accordance with Article 4(3) of
Directive (EU) 2019/790 and the national provisions transposing it.

No permission for such use has been granted beyond what the licence in
`LICENSE` grants. This reservation does not change that licence: uses the
licence permits remain permitted on its terms, including its attribution and
share-alike conditions.

Reservation made on 2026-10-19. Requests for permission: contact the
rightsholder through the contact listed in this repository.
