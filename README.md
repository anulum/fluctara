# Fluctara

<p align="center">
  <img src="docs/assets/fluctara_repo_header.png" width="1280" alt="Fluctara — Rust-first SCPN audio engine with biometric feedback: the closed loop from protocol to synthesis, listener, sensors, EVS and PID around the 16 SCPN layers">
</p>

[![CI](https://github.com/anulum/fluctara/actions/workflows/ci.yml/badge.svg)](https://github.com/anulum/fluctara/actions/workflows/ci.yml)
[![Coverage](https://codecov.io/gh/anulum/fluctara/branch/main/graph/badge.svg?precision=2)](https://codecov.io/gh/anulum/fluctara)
[![Version](https://img.shields.io/badge/version-0.5.3-blue)](https://github.com/anulum/fluctara/releases)
[![Docs](https://img.shields.io/badge/docs-manual-blue)](docs/manual/index.md)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
[![REUSE status](https://api.reuse.software/badge/github.com/anulum/fluctara)](https://api.reuse.software/info/github.com/anulum/fluctara)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/anulum/fluctara/badge)](https://scorecard.dev/viewer/?uri=github.com/anulum/fluctara)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/17888/badge)](https://www.bestpractices.dev/projects/17888)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24985458.svg)](https://doi.org/10.5281/zenodo.24985458)
[![Python 3.14+](https://img.shields.io/badge/python-3.14%2B-blue)](https://www.python.org/downloads/)
[![Rust](https://img.shields.io/badge/engine-Rust-orange)](https://www.rust-lang.org/)
[![GitHub Sponsors](https://img.shields.io/badge/GitHub%20Sponsors-anulum-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/anulum)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-anulum-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/anulum)

**Rust-first SCPN audio engine with biometric feedback and Python orchestration.** Fluctara computes an audio
stimulus from a model of coupled oscillators, measures the listener's biometric response against a baseline and
adjusts the session while it runs.

**[Website](https://fluctara.com)** · **[Web app](https://app.fluctara.com)** ·
[Developers](https://fluctara.com/developers/) · [Evidence](https://fluctara.com/evidence/) ·
[Safety](https://fluctara.com/safety/) · [Manual](https://fluctara.com/manual/) · [System map](ECOSYSTEM.md) ·
[Changelog](CHANGELOG.md) · [Roadmap](ROADMAP.md)

> **Active development.** The Rust audio engine (<!-- metric:rust_crates -->20<!-- /metric --> crates, <!-- metric:rust_tests -->1,200+<!-- /metric --> tests), SCPN physics bridge, closed-loop control pipeline, and the API layer (<!-- metric:rest_operations -->2,300+<!-- /metric --> REST operations across <!-- metric:rest_routers -->210+<!-- /metric --> routers, <!-- metric:ws_endpoints -->24<!-- /metric --> WebSocket endpoints) serve the Next.js web platform in production at app.fluctara.com and are available for local development and testing. Clinical validation, production hardening, and real-device integration testing are ongoing, and the public API may still change.

**Version:** 0.5.3<br>
**Status:** <!-- metric:python_tests -->19,000+<!-- /metric --> Python + <!-- metric:rust_tests -->1,200+<!-- /metric --> Rust test functions | <!-- metric:rust_crates -->20<!-- /metric --> Rust crates | <!-- metric:python_modules -->1,400+<!-- /metric --> Python modules across <!-- metric:python_packages -->120+<!-- /metric --> packages | <!-- metric:rest_routers -->210+<!-- /metric --> REST routers + <!-- metric:ws_routers -->14<!-- /metric --> WebSocket routers | <!-- metric:sphinx_pages -->130+<!-- /metric --> Sphinx documentation pages | <!-- metric:device_types -->82<!-- /metric --> catalogued device types (<!-- metric:device_adapters_unqualified -->38<!-- /metric --> with an unqualified adapter)

_Marked counts in this document are measured by `python tools/repo_metrics.py --write`; `--check` and a unit test fail when one drifts. Counts of 100 or more are lower bounds at two significant digits._

## Contents

- [What is Fluctara?](#what-is-fluctara) · [Who it's for](#who-its-for) · [What you can build](#what-you-can-build) · [How a session works](#how-a-session-works)
- [Feature highlights](#feature-highlights) · [Evidence and limitations](#evidence-and-limitations) · [Privacy and data protection](#privacy-and-data-protection) · [Security and supply chain](#security-and-supply-chain)
- [For partners and investors](#for-partners-and-investors) · [Architecture](#architecture) · [Quick start](#quick-start) · [Docker](#docker) · [Devices](#devices)
- [Key concepts](#key-concepts) · [Test suite](#test-suite) · [Documentation](#documentation) · [API overview](#api-overview) · [CI/CD](#cicd)
- [Releases and versioning](#releases-and-versioning) · [Support, governance and contributing](#support-governance-and-contributing) · [License](#license) · [Citation](#citation) · [Disclaimer](#disclaimer)

## What is Fluctara?

Most audio-entrainment tools play a fixed frequency from a look-up table and assume the listener follows. Fluctara
**computes** the stimulus from a dynamical model, **measures** the listener's biometric response, and **adapts**
the session to the individual while it runs.

Three ideas set it apart:

1. **Physics-first, not frequency tables.** Protocols are derived from a 16-layer coupled-oscillator model (SCPN — Self-Consistent Phenomenological Network) integrated with a stochastic solver, not from a hard-coded list of "10 Hz = relaxation" mappings.
2. **Measured, not assumed.** The EVS (Entrainment Verification Score) engine compares how much of the recorded EEG spectrum sits at and around the target frequency with a resting baseline. The closed loop uses it as its measure of entrainment depth; on its own, a score is not evidence that entrainment occurred or that a session had any effect.
3. **Closed-loop, not open-loop.** Real-time EEG and heart-rate feedback drives a PID controller that adjusts frequency, intensity and modality. A separate comfort and signal supervisor stops the output when heart rate leaves its range, heart-rate variability falls below its floor or the sensor signal fails.

Everything numerically heavy runs in Rust (<!-- metric:rust_crates -->20<!-- /metric --> crates); Python/FastAPI
orchestrates it and exposes it as a versioned HTTP and WebSocket API. You can use Fluctara as a **library**
(generate audio in-process), an **embeddable SDK** (`fluctara.embed` — run the closed loop with no server), a
**service** (the full REST and WebSocket backend), or a **native host core** (a versioned C ABI and UniFFI
bindings for desktop and mobile hosts).

## Who it's for

- **Neurotech and digital-health product teams** who need a physics-grounded entrainment backend instead of building oscillator maths, DSP and device plumbing from scratch.
- **Researchers** in sleep, attention, HRV and autonomic regulation, and consciousness science who want reproducible, parameterised protocols with per-session outcome data and FHIR-ready clinical instruments (PHQ-9, GAD-7, ISI).
- **Device and wearable makers** who want a ready adapter layer (a catalogue of <!-- metric:device_types -->82<!-- /metric --> device types across EEG, heart-rate, fNIRS and metabolic sensors, each connection path with its status; <!-- metric:device_adapters_unqualified -->38<!-- /metric --> have implemented adapters and none is hardware-qualified yet) feeding a closed-loop engine.
- **Application developers** building sleep, focus, meditation or biofeedback products on a documented API rather than a black-box audio file.
- **Partners and investors** who want to see what runs today, what is measured, and what is still open — see [For partners and investors](#for-partners-and-investors).

## What you can build

| Use case | How Fluctara supports it |
|----------|--------------------------|
| **Sleep and circadian apps** | Delta-band slow-wave protocols with closed-loop tracking; circadian phase alignment; sleep-debt and chronotype models. |
| **Focus and performance** | Beta and gamma protocols with EVS tracking the target band in real time; individual-alpha-frequency (IAF) relative targeting. |
| **Clinical and translational research** | Parameterised protocols with PHQ-9, GAD-7 and ISI outcome tracking, adverse-event capture, FHIR R4 export, dose-response and washout modelling. |
| **Closed-loop neurofeedback** | Live EEG and heart-rate signals drive PID adaptation of the stimulus, with EVS as the feedback signal and the comfort supervisor as the stop. |
| **Meditation and wellbeing** | Theta and alpha protocols with progressive depth curves and session-over-session personalisation. |
| **Group and social sessions** | Multi-participant WebSocket rooms with shared state and cross-worker fan-out. |

Fluctara is a **research-grade engine and API**, not a cleared medical device — see the [Disclaimer](#disclaimer)
and [Evidence and limitations](#evidence-and-limitations). It sits in the neurotech, digital-therapeutics and
wellness-audio space as the computational and physiological-feedback layer other products build on.

## How a session works

```mermaid
flowchart LR
    P[Protocol and<br/>listener profile] --> M[SCPN model<br/>16 coupled oscillator layers]
    M --> S[Rust audio synthesis<br/>binaural · isochronic · noise]
    S --> L((Listener))
    L --> D[Sensors<br/>EEG · heart rate · HRV]
    D --> E[EVS and<br/>biometric features]
    E --> C[PID adaptation]
    C --> S
    D --> G[Comfort and<br/>signal supervisor]
    G -->|trip: output ramps to zero| S
```

1. **Compute.** A protocol and the listener's profile set the targets; the SCPN model turns them into frequencies, intensities and transitions, and the Rust engine synthesises the audio.
2. **Measure.** Sensor data arrives over BrainFlow, Web Bluetooth, WebSerial, WebUSB or Lab Streaming Layer. The engine scores EVS against a resting baseline and extracts heart-rate and HRV features.
3. **Adapt.** The PID controller moves the stimulus towards its target. The supervisor trips on a non-finite sample, on heart rate outside its default 42–115 bpm range, on HRV below its floor, or when every safety input is missing; optical output then drops to zero at once, and audio and haptic output follow a 3-second ramp and stay at zero until confirmed. The supervisor does not classify seizures or make a medical diagnosis.

## Feature highlights

| Capability | Detail |
|-----------|--------|
| **SCPN Physics** | 16-layer coupled oscillator model, Euler-Maruyama stochastic integrator (UPDE), phase-amplitude coupling |
| **Audio Synthesis** | Binaural beats, isochronic tones, spatial audio, noise generators — all in Rust; an allocation-free `no_std` DSP core for real-time hosts |
| **Closed-Loop Control** | Real-time PID feedback from EEG and heart-rate signals to entrainment parameters, under a comfort and signal supervisor with a 60-second flight recorder |
| **Clinical Protocols** | PHQ-9, GAD-7, ISI outcome tracking, FHIR R4 export, CPT code assignment |
| **EVS Scoring** | Entrainment Verification Score — a 0–100 composite of the spectral power at and around the target frequency against a resting baseline |
| **Devices** | Catalogue of <!-- metric:device_types -->82<!-- /metric --> device types with the status and requirement of every connection path; <!-- metric:device_adapters_unqualified -->38<!-- /metric --> have implemented adapters (BrainFlow, Web Bluetooth, WebSerial/WebUSB, LSL or the Google Health import), none hardware-qualified yet; the rest are not integrated |
| **Rust Engine** | <!-- metric:rust_crates -->20<!-- /metric --> crates: audio synthesis, DSP kernels, SCPN physics, signal processing, closed loop, EVS, SSGF, consciousness metrics, stochastic computing, WebAssembly, native host core, local ONNX inference |
| **API Surface** | <!-- metric:rest_routers -->210+<!-- /metric --> REST routers, <!-- metric:ws_routers -->14<!-- /metric --> WebSocket routers, Pydantic request/response models |
| **ORM Layer** | <!-- metric:db_models -->77<!-- /metric --> SQLAlchemy models behind <!-- metric:persistent_stores -->68<!-- /metric --> persistent domain stores, Alembic migrations, repository pattern |
| **Test Coverage** | <!-- metric:total_tests -->20,000+<!-- /metric --> test functions (<!-- metric:python_tests -->19,000+<!-- /metric --> Python + <!-- metric:rust_tests -->1,200+<!-- /metric --> Rust), <!-- metric:coverage_floor -->100.00 %<!-- /metric --> combined coverage floor in CI |
| **Feature Reference** | Heun integrator, Welch PSD, sample/permutation entropy, DFA, 1/f slope, chirped beats, ISO 226, stochastic resonance, PLV, RSA, artefact classifier, heart-brain coherence, IAF-relative, closed-loop PID, sigmoid, adverse events, ultradian BRAC, dose-response, washout, reproducibility, polyvagal, sleep debt, neural efficiency, Discovery Engine, Session Context — see the [feature reference](docs/manual/theory/feature-reference.md) |

## Evidence and limitations

Fluctara publishes what it measures and says what it has not shown.

### What is measured and published

- **Verification.** [VALIDATION.md](VALIDATION.md) lists the test matrix, the CI validation gates, the disposable browser fixture lifetime and the Rust–Python bridge checks. Every count in this README is measured, and CI fails when one drifts.
- **Public evidence.** The website's [evidence](https://fluctara.com/evidence/) and [reliability](https://fluctara.com/reliability/) pages, and the [claim registry](docs/trust/claim-registry.md) that ties public statements to their sources.
- **Method.** The [manual's theory section](docs/manual/theory/) documents each model and score with its parameters, defaults and source files, including what each output does not show.

### What has not been shown

- **No clinical validation.** No study has shown that a Fluctara session has a clinical or physiological effect. The clinical instruments (PHQ-9, GAD-7, ISI) collect research data only.
- **No hardware qualification.** <!-- metric:device_adapters_unqualified -->38<!-- /metric --> device types have implemented adapters; none is hardware-qualified yet.
- **Scores are measurements, not outcomes.** EVS describes the recorded spectrum against a baseline; a high score or a verified flag is not evidence that entrainment occurred.
- **Models are models.** SCPN is a phenomenological model, not a validated physiological one. SSGF outputs are simulation observables and audio intent without a biological-effect qualification. The Cosmic Geometry Protocol is speculative: its score and protocol mapping are carried over from a predecessor design and are not evidence of any effect.
- **Not a medical device.** Fluctara is not FDA-cleared or CE-marked and is not intended to diagnose, treat or prevent any condition.

## Privacy and data protection

Biometric data is special-category data under GDPR Art. 9 and the Swiss FADP. The full notice is
[PRIVACY.md](PRIVACY.md), and the processing register is
[RECORD_OF_PROCESSING_ACTIVITIES.md](RECORD_OF_PROCESSING_ACTIVITIES.md).

- **Explicit, granular consent.** Each biometric stream needs its own explicit consent, which can be withdrawn at any time through the API or the app settings.
- **Encrypted health records.** Health, clinical, sleep and session-analysis stores encrypt their records with AES-256-GCM before writing them; the key is kept outside the database. Raw streams are processed in memory during a session and are not persisted unless the user turns session recording on.
- **Rights through the API.** Access, export, rectification, erasure and consent withdrawal each have an endpoint; requests are answered within 30 days.
- **Accountable erasure.** An erasure deletes the consent records, but first keeps a minimised proof of each consent decision (GDPR Art. 7(1)) — the keyed account hash, purpose, notice version, decision and times, never an e-mail address, IP address or free text — and deletes that proof three years later.
- **EU hosting.** The managed service runs on a server in Germany under an Art. 28 GDPR data processing agreement.

The [data-flow map](docs/trust/data-flow.md) and [threat model](docs/trust/threat-model.md) show where personal
data goes and how it is protected.

## Security and supply chain

- **Reporting.** E-mail **protoscience@anulum.li** with the subject `[security] fluctara`; see [SECURITY.md](SECURITY.md) for the response timeline and scope, and [SECURITY-INSIGHTS.yml](SECURITY-INSIGHTS.yml) for the machine-readable profile.
- **Trust bundle.** [`docs/trust/`](docs/trust/README.md) holds the threat model, data-flow map, claim registry, provenance policy and CycloneDX SBOMs of the Python runtime and the Rust workspace.
- **Pinned dependencies.** Every CI and runtime environment installs from hash-locked requirement files, and the Rust workspace builds from its committed `Cargo.lock`.
- **Scanning in CI.** pip-audit over every committed lock, bandit (medium severity and above), cargo-audit, OSV-Scanner, and a gitleaks whole-history secret scan that must catch a planted secret before it is trusted.
- **Static analysis in CI.** ruff, mypy in strict mode, Pyright as a second type checker, cargo clippy with zero warnings, actionlint, hadolint, ShellCheck on every shell script, REUSE licence compliance, typos, yamllint, Markdown lint and TOML formatting.
- **Coverage.** The combined Python coverage of the unit, integration and native-runtime lanes must stay at or above <!-- metric:coverage_floor -->100.00 %<!-- /metric -->.

## For partners and investors

- **What runs today.** The backend serves [api.fluctara.com](https://api.fluctara.com/ready) and the web app at [app.fluctara.com](https://app.fluctara.com), both deployed from tagged releases after green CI; the public website is [fluctara.com](https://fluctara.com).
- **How it integrates.** As a Python library, an embedded closed-loop SDK, a REST and WebSocket service, WebAssembly modules for the browser, or a native host core for desktop and mobile apps.
- **How it is licensed.** Open source under AGPL-3.0-or-later, with commercial licences for proprietary use, OEM embedding and closed-source derivatives.
- **How it is engineered.** <!-- metric:total_tests -->20,000+<!-- /metric --> test functions, a <!-- metric:coverage_floor -->100.00 %<!-- /metric --> coverage floor, hash-locked dependencies and published SBOMs — see [Security and supply chain](#security-and-supply-chain).
- **What is still open.** Clinical validation, hardware qualification of the device adapters and regulatory clearance — see [Evidence and limitations](#evidence-and-limitations) and the [roadmap](ROADMAP.md).
- **Contact.** protoscience@anulum.li · [www.anulum.li](https://www.anulum.li)

## Architecture

The whole system is mapped in [ECOSYSTEM.md](ECOSYSTEM.md): repositories and runtimes, request and
session paths, every backend domain, the native engine and its bindings, the web app, devices, quality
gates and release. [ARCHITECTURE.md](ARCHITECTURE.md) describes the backend layers. The diagram below shows
the Rust workspace.

```mermaid
graph TD
    subgraph "Rust Workspace (fluctara-rs/) — All Computation"
        A[fluctara-types] --> B[fluctara-core]
        DSP[fluctara-dsp-core<br/>no_std real-time DSP]
        B --> C[fluctara-physics<br/>UPDE Solver · L16 Closure]
        B --> D[fluctara-signal<br/>FFT · HRV · Coherence]
        B --> E[fluctara-audio<br/>Binaural · Isochronic · Spatial]
        C --> F[fluctara-entrainment<br/>Phase Sequencing · Protocols]
        D --> G[fluctara-evs<br/>EVS Scoring Engine]
        C --> H[fluctara-ssgf<br/>Geometry Engine]
        C --> I[fluctara-consciousness<br/>PGBO · TCBO Metrics]
        G --> J[fluctara-closedloop<br/>PID · Supervisor · State]
        F --> J
        DSP --> J
        B --> K[fluctara-protocols<br/>PLL · IAF · PAC · Breath]
        B --> L[fluctara-analytics<br/>Correlation · Sensor Fusion]
        B --> R[fluctara-sc<br/>Stochastic Computing]
        ONNX[fluctara-onnx<br/>shared ONNX Runtime] --> S[fluctara-llm<br/>Local Language Model]
        J --> T[fluctara-wasm<br/>Browser DSP · wasm-bindgen]
        J --> TW[fluctara-worklet-wasm<br/>AudioWorklet DSP]
        J --> HC[fluctara-host-core<br/>C ABI · UniFFI]
    end

    subgraph "PyO3 Bridge"
        J --> M[fluctara-python<br/>Rust → Python FFI via maturin]
    end

    subgraph "Python Package (src/fluctara/) — Orchestration"
        M --> N[FastAPI Server<br/>REST + WebSocket API]
        N --> O[Persistent Stores<br/>SQLAlchemy · Alembic]
        N --> P[Device Catalogue<br/>adapters with connection status]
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
| **Rust Crates** (<!-- metric:rust_crates -->20<!-- /metric -->) | Audio synthesis, DSP kernels, SCPN physics, signal processing, closed-loop control, EVS, SSGF, consciousness metrics, protocols, analytics, stochastic computing, WebAssembly, native host core, local ONNX inference | All computation. PyO3 bindings via `fluctara-python`. |
| **Python Core** (<!-- metric:python_modules -->1,400+<!-- /metric --> modules across <!-- metric:python_packages -->120+<!-- /metric --> packages) | FastAPI server, ORM engines, device adapters, clinical stack, intelligence layer | Orchestration; heavy numerics run in Rust. |
| **API Layer** | <!-- metric:rest_routers -->210+<!-- /metric --> REST routers, <!-- metric:ws_routers -->14<!-- /metric --> WebSocket routers | Versioned under `/api/v1/`. Pydantic models. |
| **Database** | SQLAlchemy ORM, Alembic migrations, repository pattern | <!-- metric:db_models -->77<!-- /metric --> models, lazy imports, deferred startup. |

### Rust Crates

| Crate | Purpose | Key Algorithms |
|-------|---------|----------------|
| `fluctara-types` | Shared types, errors and configuration | — |
| `fluctara-core` | Scoring engine, token gating, safety kernel | UCB optimisation, linear gradient models |
| `fluctara-dsp-core` | Allocation-free `no_std` real-time audio DSP kernels | Oscillators, biquads, K-weighting, coloured and velvet-pink noise, de-click parameter ramps |
| `fluctara-physics` | SCPN physics | UPDE Kuramoto integrator (Euler-Maruyama), L16 closure, SEC functional |
| `fluctara-signal` | Signal processing | HRV analysis, EEG FFT, coherence, filters, EDF+ writer, voice analysis |
| `fluctara-audio` | Audio synthesis engine | Binaural beats, isochronic tones, carriers, spatial mixing, noise generators |
| `fluctara-entrainment` | Protocol engine | Brainwave targets, phase sequencing, adaptive transitions |
| `fluctara-evs` | Entrainment Verification Score | Real-time composite of EEG spectral power against a baseline |
| `fluctara-ssgf` | SSGF geometry engine | Decoder, micro-cycle, spectral bridging, costs, audio mapping |
| `fluctara-consciousness` | Consciousness metrics | Phase-gradient binding operator (PGBO), topological complexity (TCBO) |
| `fluctara-closedloop` | Closed-loop controller | PID, adaptation mapper, state machine, comfort and signal supervisor |
| `fluctara-protocols` | Protocol computation | Phase-lock loop, breath analysis, IAF detection, phase-amplitude coupling |
| `fluctara-analytics` | Analytics computation | Correlation, time-lagged analysis, sensor fusion, UCB optimisation |
| `fluctara-sc` | Stochastic computing engine | Bipolar encoding, chaos-modulated generators, dense SCPN simulation |
| `fluctara-wasm` | WebAssembly bindings | Browser-side DSP via wasm-bindgen |
| `fluctara-worklet-wasm` | Minimal AudioWorklet WebAssembly bindings | Closed-loop DSP inside the browser's audio thread |
| `fluctara-host-core` | Native host core | Versioned C ABI and UniFFI bindings for desktop and mobile hosts |
| `fluctara-onnx` | ONNX Runtime environment | The one process-wide runtime shared by the engines |
| `fluctara-llm` | Local language model engine | ONNX inference for the cognitive coach backend |
| `fluctara-python` | FFI bridge | PyO3 bindings exposing the crates to Python |

## Quick Start

### Requirements

- Python 3.14+
- Rust toolchain (optional — needed for the native engine, which some features require)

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
# A 60-second binaural WAV: 400 Hz carrier, 10 Hz beat
fluctara generate -o session.wav --duration 60 --carrier 400 --beat 10

# The baseline band-power pipeline on seeded synthetic EEG (no device needed)
fluctara calibrate --duration 10

fluctara --version
fluctara --help   # also: serve, ops, conformance, device-bench, edge-sync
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

- [`examples/notebooks/quickstart.ipynb`](examples/notebooks/quickstart.ipynb) — an end-to-end walkthrough: **compute** a binaural protocol, **close the loop** on biometric feedback, and **measure** EVS from a raw EEG stream.
- [`examples/quickstart.py`](examples/quickstart.py) — generate a 30-second binaural WAV in a few lines.
- [`examples/audio_generation.py`](examples/audio_generation.py), [`examples/session_management.py`](examples/session_management.py) — audio and session APIs.

## Docker

The container supports self-hosting and development. The managed FLUCTARA service runs under systemd
behind Caddy and is released with `deploy/release.sh`. The image installs the application in editable mode,
installs dependencies from the hash-pinned runtime lock (`docs/trust/sbom/requirements-runtime-py3.14.txt`),
and builds the native engine for CPython 3.14 from `fluctara-rs/Cargo.lock`. The build checks that the engine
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

`GET /api/v1/devices/catalog` lists <!-- metric:device_types -->82<!-- /metric --> device types. Each entry names every path by which the device's data could reach FLUCTARA, that path's status, and what it still needs. No device is hardware-qualified.

| Status | Devices |
|--------|---------|
| **Adapter implemented, unqualified** (<!-- metric:device_adapters_unqualified -->38<!-- /metric -->) | OpenBCI Cyton, OpenBCI Cyton+Daisy, OpenBCI Ganglion, OpenBCI Ganglion (native BLE), Muse 2, Muse S, Muse S via BLED112, Muse 2 via BLED112, Muse 2016, Muse 2016 via BLED112, Enophone, Neurosity Crown, g.tec Unicorn Hybrid Black, BrainBit, BrainBit via BLED112, Callibri Yellow (EEG), Callibri Yellow (EMG), Callibri Yellow (ECG), FreeEEG32, FreeEEG128, IronBCI32, Mentalab Explore 4, Mentalab Explore 8, Mentalab Explore+ 8, Mentalab Explore+ 32, NeuroPawn Knight, NeuroPawn Knight IMU, Generic BLE Heart Rate, Generic BLE Pulse Oximeter (0x1822), Generic BLE Health Thermometer (0x1809), Lab Streaming Layer (LSL) Stream, Polar H10, Polar Verity Sense, Fitbit, Oura Ring, WHOOP Band, Withings, Shimmer3 GSR+ |
| **Simulated** (generated in the server for testing) | Synthetic EEG, Synthetic Heart Rate |
| **Not integrated** | PiEEG, Movesense HR2, Movesense Flash, ANT Neuro eego EE-410, EE-411, EE-430, EE-211, EE-212, EE-213, EE-214, EE-215, EE-221, EE-222, EE-223, EE-224, EE-225, EE-511, Emotiv EPOC X, Emotiv Insight, FocusCalm, Mendi fNIRS, Garmin, Samsung Health, Huawei Health, Apple Watch, Eight Sleep, Terra (Unified API), OYMotion gForcePro, OYMotion gForceDual, HeartMath, Spire, Lief, Apollo Neuro, Dexcom CGM, FreeStyle Libre, EmotiBit, OB3000, OB5000MAX, Sync-Uno, Sync-Trio, Sync-Neo, Sync-Octo |

A device that cannot be connected is refused with its requirement; nothing falls back to generated data. Browser adapters run in Chromium browsers (Web Bluetooth, WebSerial, WebUSB); Safari, iOS and Firefox need a local installation. The [wellness tracker](docs/manual/api/wellness-tracker.md) imports saved readings from Google Health (Fitbit), Oura, WHOOP, Withings and Polar. Each import requires operator setup and OAuth consent. None provides a live stream. See [Devices & Hardware Integration](docs/manual/api/devices.md).

## Key Concepts

**SCPN** — Self-Consistent Phenomenological Network. A 16-layer coupled oscillator framework that models neural synchronisation dynamics. The Unified Phase Dynamics Equation (UPDE), a stochastic Kuramoto-type equation, governs layer evolution using Euler-Maruyama integration. Each layer represents a distinct timescale of oscillation, from fast gamma (~40 Hz) through slow delta (~1 Hz) to ultra-slow circadian rhythms. See [SCPN](docs/manual/theory/scpn.md).

**EVS** — Entrainment Verification Score. A composite metric (0–100) computed from an EEG signal against a target frequency: how much of the recorded spectrum sits at and around the target compared with a resting baseline. The EVS engine runs in Rust for real-time scoring during active sessions. See [EVS](docs/manual/theory/evs.md).

**SSGF** — Spectral Sampling Gradient Field, an experimental compiled 16-layer phase/topology model. Requests are bounded (finite parameters, at most 100 outer cycles per request and 200 per geometry session), and the authenticated app's Geometry lab exposes its controls and native history. Outputs are simulation observables and audio intent, without a biological-effect qualification. See the [Geometry lab guide](docs/manual/userguide/ssgf-workspace.md) and [parameters, protocol and lifetime](docs/manual/theory/ssgf.md).

**Closed-Loop Control** — Real-time PID feedback from biometric sensors to entrainment parameters. The adaptation mapper translates EVS scores into protocol adjustments (frequency, intensity, modality mix); the comfort and signal supervisor stops the output when its limits trip.

**CGP** — Cosmic Geometry Protocol. Planetary positions from an ephemeris, angular separations and planetary frequencies reduced by octaves into the audio range, implemented in Rust with an exact Python port. Speculative: its score and protocol mapping are a predecessor design, not evidence of any effect.

## Test Suite

<!-- metric:total_tests -->20,000+<!-- /metric --> test functions across two languages:

| Layer | At least | Framework |
|-------|------:|-----------|
| Rust (`#[test]` functions) | <!-- metric:rust_tests -->1,200+<!-- /metric --> | `cargo test` |
| Python unit tests | <!-- metric:python_tests_unit -->10,000+<!-- /metric --> | pytest |
| Python integration | <!-- metric:python_tests_integration -->8,400+<!-- /metric --> | pytest |
| Python e2e | <!-- metric:python_tests_e2e -->350+<!-- /metric --> | pytest (+ Playwright browser smoke; self-skips without it) |
| Python, other (top-level and support modules) | <!-- metric:python_tests_other -->39<!-- /metric --> | pytest |
| **Total** | **<!-- metric:total_tests -->20,000+<!-- /metric -->** | |

Counts are `def test_` definitions (the `tools/repo_metrics.py` method); pytest
collects more instances because many are parametrised.

CI runs the unit + integration suite as a plain full-suite pass on Python 3.15
in eight shards, and on 3.14 as a fourteen-way sharded coverage run whose partials are
combined and gated at <!-- metric:coverage_floor -->100.00 %<!-- /metric -->; the whole suite runs once more on 3.14 against the
maturin-built Rust extension, and Rust (fmt, clippy, test) on every push.

The Python test extra installs HTTPX2 for Starlette's `TestClient`. To run the
optional SCPN comparison CLI outside a development installation, run
`pip install '.[all,parity]'` in the source folder and then
`python -m fluctara.parity.scpn_slice --help`.
If `--standalone-python` selects another environment, install the comparison
application and its own `TestClient` dependencies there.

## Documentation

The manual of each release is at [fluctara.com/manual](https://fluctara.com/manual/). Its source in
[`docs/manual/`](docs/manual/index.md) describes the present `main` and is organised by topic:

| Section | Covers |
|---------|--------|
| Getting Started | Overview, installation, quickstart, first session |
| Theory & Science | SCPN, clinical protocols, EVS, SSGF, consciousness gates, audio synthesis, feature reference |
| Architecture | Overview, Rust crates, Python packages, database, middleware, lazy registry, native documentation |
| API Reference | REST and WebSocket routers, with the contracts rendered from their own source |
| User Guide | CLI, configuration, devices, protocols and the app's workspaces |
| Operations | Fulfilment, delivery, storefront, evidence migration, observability, reliability ledger, disaster recovery, audio-routing calibration |
| Tutorials | Binaural session, closed-loop, clinical protocol, SCPN exploration |
| Performance | Coverage, startup, audio generation, protocol engine, consciousness gate, closed-loop, contract types |

Build the manual: `pip install -e ".[docs]" && mkdocs build --strict`, or `mkdocs serve` to
read it locally. The build is gated in CI, so an unresolved cross-reference or a page missing
from the navigation fails rather than reaching a reader.

The `docs/sphinx/` reStructuredText tree these pages were converted from is retained and
built in CI with every warning as an error (`python -m sphinx -W --keep-going -b html
docs/sphinx build/sphinx`, pinned by `requirements/ci/requirements-ci-sphinx-py3.14.txt`).

## API Overview

REST endpoints under `/api/v1/` across <!-- metric:rest_routers -->210+<!-- /metric --> routers (<!-- metric:rest_operations -->2,300+<!-- /metric --> operations). The main domains:

| Domain | Purpose |
|--------|---------|
| Audio | Generate, stream, configure entrainment audio |
| Biometrics | Ingest and query biometric data from devices |
| Entrainment | Protocol CRUD, session management, phase tracking |
| EVS | EVS scoring, baseline calibration, history |
| SCPN | Live physics bridge, state inspection, parameter tuning |
| Clinical | Outcome tracking (PHQ-9, GAD-7, ISI), FHIR R4, reports |
| Devices | Device catalogue, connection management, data streams |
| Sessions | Session persistence, replay, debrief |
| Privacy | Consent, export, erasure and the rights journal |
| Intelligence | Analytics, recommendations, monitoring, predictions |
| Community | Group sessions, challenges, gamification |
| Enterprise | Multi-tenant, marketplace, SDK, federated learning |

<!-- metric:ws_routers -->14<!-- /metric --> WebSocket routers (<!-- metric:ws_endpoints -->24<!-- /metric --> endpoints): `/ws/scpn`, `/ws/entrainment`, `/ws/evs`, `/ws/ssgf`, `/ws/devices`, `/ws/closedloop`, `/ws/orchestrator`, `/ws/auth`, `/ws/breath-pacer`, `/ws/cymatics`, `/ws/group-session`, `/ws/lazarus`, `/ws/notifications`, `/ws/vibrana`

Health check: `GET /health`

## CI/CD

`ci.yml` runs nine reusable workflows on every push and pull request to `main`, and `required-gate` passes only
when all of them pass.

| Workflow | Jobs | What it checks |
|----------|------|----------------|
| Unit quality | `host-core`, `native-wheels`, `python`, `python-gates`, `test-rigour`, `python-compatibility`, `development-container`, `storefront-coverage`, `coverage`, `shard-timings`, `rust` | Plain full-suite pass on 3.15 in eight duration-balanced shards; the 3.14 coverage run in fourteen shards; exact-coverage gates; run-time type checks and warnings as errors; arm64 and free-threaded Python; the development container; cargo test |
| Compiler and FFI | `native-runtime`, `python-with-rust`, `python-with-rust-suite`, `rust-shard-timings` | The suite against the shared maturin-built Rust extension, in eight shards, and the Rust-runtime coverage artefact |
| Coverage evidence | `coverage-gate` | Holds the unit shards to 99.85 %, combines them with the runtime lanes and enforces the <!-- metric:coverage_floor -->100.00 %<!-- /metric --> floor on the union; a push then shows the result on [Codecov](https://codecov.io/gh/anulum/fluctara) |
| Integration runtime | `postgres`, `redis`, `browser-fixture-lifetime` | PostgreSQL migrations and stores; the stores shared through Redis; the disposable browser fixture lifetime |
| Product validation | `studio-export-qualification`, `browser-smoke` | Studio export qualification and a Playwright browser smoke |
| Experience bundles | `experience-bundles` | The packaged experience bundles |
| Static analysis | `workflow-policy`, `python-lint`, `mypy`, `licence`, `rust-lint`, `lean-proofs`, `dockerfile-lint`, `spelling`, `config-lint` | Workflow governance and preflight/CI parity, ruff, mypy strict, Pyright, REUSE, cargo fmt and clippy (zero warnings), the Lean proofs, hadolint, typos, yamllint, Markdown lint and taplo |
| Security | `security-python`, `security-rust`, `rust-dependency-policy`, `osv-scan`, `semgrep`, `secret-scan`, `codeql`, `dependency-review` | pip-audit and bandit, cargo-audit, cargo-deny, OSV-Scanner, CodeQL, the dependencies a change adds, Semgrep against a list of reviewed findings, gitleaks with a planted-secret negative control |
| Documentation | `manual`, `sphinx`, `native-docs` | The strict MkDocs manual build, the Sphinx reference with warnings as errors, the native documentation |

`pages.yml` validates and publishes the public website [fluctara.com](https://fluctara.com) from `docs/site/` on the `gh-pages` branch.

## Releases and versioning

- The version lives in `pyproject.toml`; every change is recorded in [CHANGELOG.md](CHANGELOG.md) in the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format, and [ROADMAP.md](ROADMAP.md) lists what each release delivered and what comes next.
- Each release is an annotated tag with a [GitHub release](https://github.com/anulum/fluctara/releases), cut from a `main` commit with green CI and deployed to the managed service with `deploy/release.sh`.
- Only the deployed release receives security fixes; see [SECURITY.md](SECURITY.md).
- The web app in [anulum/fluctara.com](https://github.com/anulum/fluctara.com) is released in step with matching version numbers.

## Support, governance and contributing

- **Help and questions:** [SUPPORT.md](SUPPORT.md).
- **Contributing:** [CONTRIBUTING.md](CONTRIBUTING.md) covers development setup, commit conventions and the preflight checklist; contributors are listed in [CONTRIBUTORS.md](CONTRIBUTORS.md).
- **Governance and maintainers:** [GOVERNANCE.md](GOVERNANCE.md) and [MAINTAINERS.md](MAINTAINERS.md).
- **Conduct:** [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## License

GNU Affero General Public License v3.0 ([AGPL-3.0-or-later](LICENSE)).

Commercial licensing available for proprietary use, OEM embedding, and closed-source derivatives.
Contact: protoscience@anulum.li | www.anulum.li

The PROTOSCIENCE and ANULUM marks in `docs/assets/brand/` are owner-supplied brand assets
(`LicenseRef-Owner-Supplied-Emblem`); the repository licence grants no trademark licence for them.

## Citation

```bibtex
@software{fluctara,
  author = {Sotek, Miroslav},
  title = {Fluctara: Rust-First SCPN Audio Engine},
  year = {2026},
  doi = {10.5281/zenodo.24985458},
  url = {https://github.com/anulum/fluctara},
  license = {AGPL-3.0-or-later}
}
```

See [CITATION.cff](CITATION.cff) for the machine-readable format, including the current version.

Zenodo archives every release since 0.3.2. The DOI above always leads to the newest version; cite the DOI of a
single version, listed on [the same page](https://doi.org/10.5281/zenodo.24985458), to name exactly the code
you used.

## Disclaimer

Fluctara is a research tool and audio engine. It is **not** FDA-cleared, CE-marked, or intended to diagnose, treat, or prevent any medical condition. Clinical outcome tracking features (PHQ-9, GAD-7, ISI) are for research data collection only. EVS and the other scores are measurements, not evidence of an effect, and the comfort and signal supervisor is not a medical safety system. Always consult qualified healthcare professionals for medical decisions.

---

<p align="center">
  <a href="https://www.anulum.li">
    <img src="docs/assets/protoscience_logo.png" height="44" alt="PROTOSCIENCE">
  </a>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://www.anulum.li">
    <img src="docs/assets/brand/anulum_aaa_transparent.png" height="70" alt="ANULUM">
  </a>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://www.anulum.li">
    <img src="docs/assets/fortis_studio_logo.jpg" height="70" alt="Fortis Studio">
  </a>
  <br>
  <em>Developed by <a href="https://www.anulum.li">ANULUM</a> / Fortis Studio under PROTOSCIENCE</em>
  <br>
  © 1996–2027 Miroslav Šotek. All rights reserved. |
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
