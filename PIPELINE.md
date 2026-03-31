# Fluctara Pipeline Architecture

## Module Wiring

All modules are wired into the `SessionOrchestrator` — the central pipeline
that drives end-to-end entrainment sessions.

### Core Pipeline (always active)

| Module | Role | Latency |
|--------|------|---------|
| **EVS** | Entrainment verification scoring | 0.55 µs/sample (Rust) |
| **Entrainment** | Protocol phase execution | 0.25 µs/tick (Rust) |
| **Biometrics** | HRV/EEG signal processing | 0.31 µs/interval (Rust) |
| **ClosedLoop** | PID-based frequency adaptation | <1 µs/update (Rust) |
| **Devices** | 24 device adapters (BLE/API) | device-dependent |

### Subsystems (configured via orchestrator)

| Module | Pipeline Hook | When Active | Latency |
|--------|--------------|-------------|---------|
| **Lazarus** | `_tick_entraining()` | healing target set | 37 µs/step (Kuramoto 16-layer) |
| **Vibrana** | `_tick_entraining()` | always during entraining | 2.1 µs/sync |
| **Atlas** | `_finalize()` | session end insights | 5.4 µs/lookup |
| **Temporal** | `_finalize()` | EVS trend detection | 587 µs/cycle-detect (500 pts) |
| **Intelligence** | `_select_protocol()` | protocol recommendation | <1 ms |

### Physics Engines (Rust-accelerated)

| Engine | Operation | Throughput | Crate |
|--------|-----------|------------|-------|
| **SCPN UPDE** | 10-step evolution | 167 µs/call | fluctara-physics |
| **SSGF Geometry** | 5-step evolution | 1.01 ms/call | fluctara-ssgf |
| **Audio Binaural** | 1s stereo WAV | ~10 ms (Rust) | fluctara-audio |
| **Cymatics Chladni** | 128×128 grid | 2.75 ms/pattern | fluctara-audio |

### Standalone Services (user-facing, not in tick loop)

| Module | Purpose | Latency |
|--------|---------|---------|
| **VoiceAI** | Voice biomarker analysis | 10.7 µs/analysis |
| **Sleep** | Circadian + dream protocols | <1 ms |
| **Therapy** | CBT/ACT sessions + mood | <1 ms |
| **Community** | Marketplace + challenges | DB-dependent |
| **Gamification** | XP/achievements/leaderboard | DB-dependent |
| **Education** | Lessons + progress tracking | <1 ms |
| **Cosmic/CGP** | Planetary ephemeris | <1 ms |
| **Cymatics** | Pattern visualization | 2.75 ms |
| **Breath Pacer** | HRV coherence breathing | <1 ms |
| **GENUS** | 40 Hz gamma + cognitive battery | <1 ms |

### Middleware Pipeline (per-request)

```
Request → RequestID → AccessLog → QuotaManager → CORS → RateLimiter(auth) →
  RateLimiter(audio) → Auth → InputValidator → SecurityHeaders → Route Handler
```

| Middleware | Purpose | Overhead |
|-----------|---------|----------|
| **QuotaManager** | Tier-based rate + resource limits | <0.1 ms |
| **RateLimiter** | Per-IP sliding window | <0.1 ms |
| **InputValidator** | XSS/injection prevention | <0.1 ms |
| **SecurityHeaders** | CSP, HSTS, X-Frame-Options | <0.01 ms |
| **Auth** | JWT verification | <0.5 ms |

## Data Flow

```
Device → Biometrics → ClosedLoop → Entrainment
             ↓              ↓           ↓
            EVS          Lazarus     Vibrana
             ↓              ↓           ↓
         Temporal       Atlas       VoiceAI
             ↓              ↓           ↓
         Analytics ← Recommender ← SessionStore
```

## Rust Acceleration Summary

- **13 crates**, 518 tests
- **30 PyClasses + 47 PyFunctions** exported via PyO3
- Python fallback for all Rust functions (graceful degradation)
- Critical path (audio/EVS/entrainment/biometrics) 100% Rust
