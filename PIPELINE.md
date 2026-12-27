# Fluctara Pipeline Architecture

## SessionOrchestrator — Central Pipeline

All modules wire into `SessionOrchestrator` via `configure()`. The orchestrator
drives the full session lifecycle: IDLE → BASELINE → ADAPTING → ENTRAINING → COOLDOWN → COMPLETE.

**19 subsystem slots**, 17 actively wired on lazy init.

## Rust Path Benchmarks (PyO3, measured via Python)

The figures on this page are point estimates from one host, without a measured
spread. The [benchmark pages](docs/manual/benchmarks/coverage.md) name the
conditions of the published measurements.

### Core Real-Time Path (per-tick, <1ms budget)

| Module | Operation | Latency | Crate |
|--------|-----------|---------|-------|
| **EVS** | add_baseline_sample() | **0.4 µs** | fluctara-evs |
| **Entrainment** | tick(0.5s) | **0.2 µs** | fluctara-entrainment |
| **PLL** | phase_lock_update() | **0.2 µs** | fluctara-protocols |
| **FreqTracker** | add() | **0.2 µs** | fluctara-protocols |
| **Lazarus** | Kuramoto step(0.01) | **4.1 µs** | fluctara-physics |
| **Vibrana** | sync_with_entrainment() | **0.9 µs** | fluctara-audio |
| **Vibrana** | thirteen_fold() | **0.9 µs** | fluctara-audio |
| **Risk Score** | risk_score(5 features) | **0.9 µs** | fluctara-analytics |
| **VoiceAI** | `analyze_voice` (500 samples) | **7.5 µs** | fluctara-python |
| **Astrology** | all_positions(JD) | **5.4 µs** | fluctara-analytics |
| **Astrology** | compute_aspects(JD) | **11.8 µs** | fluctara-analytics |

### Computation-Heavy (per-call)

| Module | Operation | Latency | Crate |
|--------|-----------|---------|-------|
| **Cymatics** | chladni_pattern(128²) | **831 µs** | fluctara-audio |
| **Cymatics** | faraday_pattern(128²) | **839 µs** | fluctara-audio |
| **Cymatics** | lissajous(1000 pts) | **131 µs** | fluctara-audio |
| **Soundscape** | generate(1s rain 44.1kHz) | **4.5 ms** | fluctara-audio |
| **Generative AI** | generate(1024 samples) | **78 ns** | fluctara-audio |
| **Pearson r** | 500 data points | **32 µs** | fluctara-analytics |
| **EWMA** | 500 data points | **27 µs** | fluctara-analytics |
| **Trend Detect** | 500 data points | **15.7 µs** | fluctara-analytics |
| **Cycle Detect** | FFT 500 pts | **3.9 ms** | fluctara-analytics |

### Pipeline Composite

| Operation | Latency | Includes |
|-----------|---------|----------|
| **Full tick_entraining()** | **~140 µs** | Lazarus + Vibrana + SpaceWeather + CGM + telemetry |
| **Full `_finalize()`** | **~550 µs** | Atlas + Temporal + Wellness + Predictive + Gamification + SpaceWeather + CGM |

## Module Wiring Map

### Pipeline Hooks

| Module | Hook | When | Wired |
|--------|------|------|-------|
| **EVS** | `_tick_baseline/entraining` | Always | ✓ |
| **Biometrics** | `_feed_data` | Always | ✓ |
| **ClosedLoop** | `_tick_entraining` | Always | ✓ |
| **Entrainment** | via ClosedLoop | Always | ✓ |
| **Devices** | `_connect_device` | Session start | ✓ |
| **VoiceAI** | `_select_protocol` | Protocol selection (mood bias) | ✓ |
| **Intelligence** | `_select_protocol` | Recommendation | ✓ |
| **Lazarus** | `_tick_entraining` | Healing target active | ✓ |
| **Vibrana** | `_tick_entraining` | Visual sync | ✓ |
| **Atlas** | `_finalize` | Chakra/SCPN insights | ✓ |
| **Temporal** | `_finalize` | EVS trend analysis | ✓ |
| **Sleep** | `_finalize` | Circadian recommendation | ✓ |
| **WellnessAI** | `_finalize` | Risk assessment | ✓ |
| **Predictive** | `_finalize` | Next EVS forecast | ✓ |
| **Gamification** | `_finalize` | XP award | ✓ |
| **SpaceWeather** | `_select_protocol` | Storm → grounding override | ✓ |
| **SpaceWeather** | `_tick_entraining` | Schumann real-time modulation | ✓ |
| **SpaceWeather** | `_finalize` | Conditions snapshot in insights | ✓ |
| **CGM** | `_tick_entraining` | Glucose-aware pause/shift | ✓ |
| **CGM** | `_finalize` | CGM availability flag | ✓ |

### Standalone (user-initiated, correct design)

| Module | Purpose |
|--------|---------|
| **Community** | Social features, marketplace |
| **Therapy** | Separate CBT/ACT/DBT sessions |
| **Education** | Learning modules |
| **GENUS** | 40 Hz gamma protocol + cognitive battery |
| **Breath Pacer** | Standalone HRV breathing |
| **Cosmic/CGP** | Planetary ephemeris |
| **fNIRS** | Brain imaging sessions |

## Middleware Pipeline (per-request)

```text
→ RequestID → AccessLog → QuotaManager → CORS → RateLimiter(auth)
→ RateLimiter(audio) → Auth → InputValidator → SecurityHeaders → Handler
```

## Data Flow

```text
 SpaceWeather ──────┐
 (storm override)   │    ┌─────────────┐
     VoiceAI ───────┼───▶│  Protocol   │
     (mood bias)    │    │  Selection  │
                    │    └──────┬──────┘
                    │           ▼
Device ──▶ Biometrics ──▶ ClosedLoop ──▶ Entrainment
               │              │              │
               ▼              ▼              ▼
              EVS          Lazarus        Vibrana
               │           (healing)     (visual)
               ▼              │              │
           Temporal ◀─────────┘──────────────┘
               │                      │
  SpaceWeather │ (Schumann modulation)│
  CGM ─────────┤ (glucose adaptation) │
               ▼                      ▼
     ┌─────────────────────────────────┐
     │         FINALIZE                │
     │  Atlas (chakra insights)        │
     │  Temporal (EVS trend)           │
     │  Sleep (circadian timing)       │
     │  WellnessAI (risk check)       │
     │  Predictive (next EVS)         │
     │  Gamification (XP award)       │
     │  SpaceWeather (conditions)     │
     │  CGM (availability flag)       │
     │  Recommender (next protocol)   │
     └─────────────────────────────────┘
```

## Native Rust Criterion Benchmarks

| Benchmark | Native Rust | Via PyO3 |
|-----------|------------|----------|
| binaural 1s 44.1kHz | **1.49 ms** | ~2 ms |
| isochronic 1s 44.1kHz | **1.70 ms** | ~2 ms |
| pink noise 1s | **239 µs** | ~300 µs |
| spatial 1s | **27 µs** | ~50 µs |
| binaural 30 min | **6.23 s** | N/A |
| pearson_r(1000) | **4.0 µs** | 32 µs |
| lagged_correlation(7) | **4.3 µs** | ~8 µs |
| PLL update | **11.7 ns** | 0.2 µs |
| freq_tracker estimate | **433 ns** | 0.2 µs |
| safety_kernel(10 tok) | **132 ns** | N/A |
| safety_kernel(100 tok) | **954 ns** | N/A |
| streaming_kernel(10 tok) | **2.50 µs** | N/A |
| scorer_review | **2.52 µs** | N/A |
| full_pipeline(10 tok) | **3.86 µs** | N/A |
| SSGF decode 16×16 | **3.02 µs** | N/A |
| physics noop | **592 ps** | N/A |

## Rust Acceleration Summary

- **<!-- metric:rust_crates -->20<!-- /metric --> crates**, <!-- metric:rust_tests -->1,200+<!-- /metric --> test functions, edition 2024
- **<!-- metric:pyo3_classes -->58<!-- /metric --> PyClasses + <!-- metric:pyo3_functions -->110+<!-- /metric --> PyFunctions** registered in the PyO3 module
- Python fallback for all Rust functions (graceful degradation)
- Critical path: EVS (0.4 µs) + Entrainment (0.2 µs) + PLL (0.2 µs) = **<1 µs per tick**
- Full pipeline tick with Lazarus + Vibrana + SpaceWeather + CGM: **~140 µs**
- 50 Hz real-time budget = 20 ms → **142× headroom**
- Native PLL: **11.7 ns** per call
- SpaceWeather: Python-only (cached 300s, not compute-intensive — Rust not warranted)
- CGM: Python-only (CGMReportEngine summary/hourly — I/O bound, not compute-bound)
- ClinicalProtocolEngine: delegates to RustBinauralGenerator/RustIsochronicGenerator (NumPy fallback)
- TemporalEngine: delegates to py_detect_cycles/py_detect_trend/py_cross_correlate (NumPy fallback)
- VIBRANAEngine: all 5 geometry patterns delegate to Rust (Python fallback)
- CymaticsEngine: Chladni/Faraday/Lissajous delegate to Rust (NumPy fallback)
- LazarusEngine: Kuramoto step + phi delegate to RustLazarusEngine (NumPy fallback)
- VoiceAIEngine: voice analysis + soundscape delegate to Rust (NumPy fallback)
