# Fluctara

Consciousness-grade audio entrainment engine grounded in SCPN (Self-Consistent Phenomenological Network) coupled oscillator dynamics.

Rust-first computation with Python orchestration. 11 Rust crates, 60+ Python modules, 30+ device integrations, 1,050+ tests.

**Status:** Pre-Alpha (v0.1.0)

## Architecture

```
fluctara-rs/          Rust workspace — all computation
  crates/
    fluctara-types        Shared types and constants
    fluctara-core         Core data structures
    fluctara-physics      UPDE solver (Euler-Maruyama stochastic integrator)
    fluctara-signal       DSP: FFT, band-power, spectral analysis
    fluctara-audio        Binaural/isochronic waveform synthesis
    fluctara-entrainment  6 protocol definitions and phase sequencing
    fluctara-evs          Evoked Vibrational State scoring
    fluctara-ssgf         SSGF micro/macro cycle engine
    fluctara-consciousness  Consciousness metrics and field computation
    fluctara-closedloop   Real-time feedback control loops
    fluctara-python       PyO3 bridge (Rust → Python FFI via maturin)

src/fluctara/         Python package — FastAPI server, orchestration
  api/v1/               60+ versioned REST endpoints
  audio/                Audio engine (wraps Rust synthesis)
  biometrics/           Biometric ingestion and normalization
  closedloop/           Closed-loop coordinator
  clinical/             Outcome tracking (PHQ-9, GAD-7, ISI), FHIR R4 export
  devices/              30+ device adapters (EEG, HR, wearables, biofeedback)
  entrainment/          Protocol management
  evs/                  EVS orchestration
  intelligence/         Analytics, recommendations, monitoring
  scpn/                 SCPN bridge and knowledge layer
  ...                   Additional domain modules

tests/                pytest suites (unit, integration, e2e)
validation/           Smoke tests and validation scripts
docs/site/            Static landing page (GitHub Pages → fluctara.com)
```

## Quickstart

### Requirements

- Python 3.11+
- Rust toolchain (for building the native extension)

### Install

```bash
# Clone
git clone https://github.com/anulum/fluctara.git
cd fluctara

# Install Python package with all optional dependencies
pip install -e ".[all,dev]"

# Build the Rust extension (optional — Python fallbacks exist)
cd fluctara-rs
maturin develop --release
cd ..
```

### Run the API server

```bash
fluctara serve
# or
uvicorn fluctara.server:app --reload
```

### Run tests

```bash
# Python tests
pytest

# Rust tests
cd fluctara-rs && cargo test

# Full suite with coverage
pytest --cov=fluctara --cov-report=term-missing
```

### CLI

```bash
fluctara generate --protocol deep_focus --duration 20m -o session.wav
fluctara evs --input eeg_data.csv
fluctara health
```

## Key Concepts

**SCPN** — Self-Consistent Phenomenological Network. A 16-layer coupled oscillator framework that models neural synchronization dynamics. The Unified Phase Dynamics Equation (UPDE) governs layer evolution using Euler-Maruyama stochastic integration.

**EVS** — Evoked Vibrational State. A composite metric derived from spectral analysis of neural/biometric signals that quantifies entrainment depth.

**SSGF** — A micro/macro cycle engine that alternates between fast phase updates (micro-steps) and slow spectral bridging (macro-steps) to maintain numerical stability across timescales.

## Test Suite

1,050+ tests across two languages:

| Layer | Count | Framework |
|-------|-------|-----------|
| Rust unit tests | 304 | `cargo test` |
| Python unit tests | ~606 | pytest |
| Python integration | ~134 | pytest |
| Python e2e | 6 | pytest |
| Validation/smoke | 7 | pytest |

CI runs the full suite on every push.

## Device Integrations

30+ devices across four categories:

- **EEG & Neuroimaging** — Muse, OpenBCI, Neurosity Crown, Emotiv, FocusCalm, Mendi (fNIRS)
- **Heart Rate & Wearables** — Polar, Oura, Whoop, Fitbit, Garmin, Samsung, Huawei, Apple Watch, Withings, Eight Sleep, Terra
- **Biofeedback** — EmotiBit, HeartMath, Lief, Spire, Apollo Neuro
- **Metabolic** — Dexcom G6/G7, FreeStyle Libre

All device adapters degrade gracefully when hardware SDKs are unavailable.

## API

60+ REST endpoints under `/api/v1/`. Key domains:

- `/audio/*` — generate, stream, configure audio
- `/biometrics/*` — ingest and query biometric data
- `/entrainment/*` — protocol CRUD and session management
- `/evs/*` — EVS scoring and history
- `/scpn/*` — SCPN state inspection
- `/clinical/*` — outcome tracking, FHIR R4 export
- `/devices/*` — device catalog, connection management
- `/sessions/*` — session persistence and replay

Health check: `GET /api/v1/health`

## License

GNU Affero General Public License v3.0 (AGPL-3.0-or-later).

Commercial licensing available for proprietary use, OEM embedding, and closed-source derivatives. Contact: licensing@fluctara.com

See [LICENSE](LICENSE) for the full text.

## Citation

If you use Fluctara in your research, please cite:

```bibtex
@software{fluctara,
  author = {Sotek, Miroslav},
  title = {Fluctara},
  year = {2026},
  url = {https://github.com/anulum/fluctara},
  license = {AGPL-3.0-or-later}
}
```

See [CITATION.cff](CITATION.cff) for the machine-readable format.

## Disclaimer

Fluctara is a research tool and audio engine. It is **not** FDA-cleared, CE-marked, or intended to diagnose, treat, or prevent any medical condition. Clinical outcome tracking features (PHQ-9, GAD-7, ISI) are for research data collection only. Always consult qualified healthcare professionals for medical decisions.
