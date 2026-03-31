# Fluctara Pipeline Architecture

## SessionOrchestrator — Central Pipeline

All modules wire into `SessionOrchestrator` via `configure()`. The orchestrator
drives the full session lifecycle: IDLE → BASELINE → ADAPTING → ENTRAINING → COOLDOWN → COMPLETE.

**17 subsystem slots**, 15 actively wired on lazy init.

## Rust Path Benchmarks (PyO3, measured via Python)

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
| **VoiceAI** | analyze_voice(500 samples) | **7.5 µs** | fluctara-python |
| **Astrology** | all_positions(JD) | **5.4 µs** | fluctara-analytics |
| **Astrology** | compute_aspects(JD) | **11.8 µs** | fluctara-analytics |

### Computation-Heavy (per-call)

| Module | Operation | Latency | Crate |
|--------|-----------|---------|-------|
| **Cymatics** | chladni_pattern(128²) | **831 µs** | fluctara-audio |
| **Cymatics** | faraday_pattern(128²) | **839 µs** | fluctara-audio |
| **Cymatics** | lissajous(1000 pts) | **131 µs** | fluctara-audio |
| **Soundscape** | generate(1s rain 44.1kHz) | **4.5 ms** | fluctara-audio |
| **Pearson r** | 500 data points | **32 µs** | fluctara-analytics |
| **EWMA** | 500 data points | **27 µs** | fluctara-analytics |
| **Trend Detect** | 500 data points | **15.7 µs** | fluctara-analytics |
| **Cycle Detect** | FFT 500 pts | **3.9 ms** | fluctara-analytics |

### Pipeline Composite

| Operation | Latency | Includes |
|-----------|---------|----------|
| **Full tick_entraining()** | **121 µs** | Lazarus + Vibrana + telemetry |
| **Full _finalize()** | **~500 µs** | Atlas + Temporal + Wellness + Predictive + Gamification |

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

### Standalone (user-initiated, correct design)

| Module | Purpose |
|--------|---------|
| **Community** | Social features, marketplace |
| **Therapy** | Separate CBT/ACT/DBT sessions |
| **Education** | Learning modules |
| **GENUS** | 40 Hz gamma protocol + cognitive battery |
| **Breath Pacer** | Standalone HRV breathing |
| **Cosmic/CGP** | Planetary ephemeris |

## Middleware Pipeline (per-request)

```
→ RequestID → AccessLog → QuotaManager → CORS → RateLimiter(auth)
→ RateLimiter(audio) → Auth → InputValidator → SecurityHeaders → Handler
```

## Data Flow

```
                    ┌─────────────┐
     VoiceAI ──────▶│  Protocol   │
     (mood bias)    │  Selection  │
                    └──────┬──────┘
                           ▼
Device ──▶ Biometrics ──▶ ClosedLoop ──▶ Entrainment
               │              │              │
               ▼              ▼              ▼
              EVS          Lazarus        Vibrana
               │           (healing)     (visual)
               ▼              │              │
           Temporal ◀─────────┘──────────────┘
               │
               ▼
     ┌─────────────────────────────────┐
     │         FINALIZE                │
     │  Atlas (chakra insights)        │
     │  Temporal (EVS trend)           │
     │  Sleep (circadian timing)       │
     │  WellnessAI (risk check)       │
     │  Predictive (next EVS)         │
     │  Gamification (XP award)       │
     │  Recommender (next protocol)   │
     └─────────────────────────────────┘
```

## Rust Acceleration Summary

- **13 crates**, 518 tests, edition 2024
- **30 PyClasses + 47 PyFunctions** exported via PyO3
- Python fallback for all Rust functions (graceful degradation)
- Critical path: EVS (0.4 µs) + Entrainment (0.2 µs) + PLL (0.2 µs) = **<1 µs per tick**
- Full pipeline tick with Lazarus + Vibrana: **121 µs**
- 50 Hz real-time budget = 20 ms → **165× headroom**
