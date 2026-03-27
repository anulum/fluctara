# Rust Migration Plan — Python Computation → Rust-First

## Context

FLUCTARA's architecture mandates "Rust workspace: all computation." The PyO3 bridge already exposes 35 classes covering audio, biometrics, EVS, entrainment, SCPN, SSGF, and closed-loop. But 7 Python modules (~310 lines of pure math) still do computation in Python that belongs in Rust: PLL phase locking, HRV coherence, FFT peak detection, phase-amplitude coupling, Pearson correlation, sensor fusion, and UCB optimization.

Coverage sprint brought tests from 77% → ~97%. This plan migrates the remaining Python computation to Rust while shipping code + tests + docs together per commit.

## Architecture

**Two new Rust crates:**
1. `fluctara-protocols` — PLL, breath analyzer, IAF detector, PAC analyzer
2. `fluctara-analytics` — correlation engine, sensor fusion, UCB optimizer

**Extend existing:**
3. `fluctara-python` — PyO3 bindings for new crates

**Update Python wrappers** with `HAS_RUST` fallback pattern.

## Tier 1: Signal Processing (protocols)

| # | Task | Rust file | Python file | Lines |
|---|------|-----------|-------------|-------|
| 1 | Crate scaffold | `fluctara-protocols/` | — | — |
| 2 | PLL + FreqTracker | `pll.rs` | `protocols/cross_modal.py` | ~65 |
| 3 | Breath analyzer | `breath.rs` | `protocols/breath_pacer.py` | ~40 |
| 4 | IAF detector | `iaf.rs` | `protocols/iaf.py` | ~23 |
| 5 | PAC analyzer | `pac.rs` | `protocols/theta_gamma.py` | ~41 |

## Tier 2: Analytics

| # | Task | Rust file | Python file | Lines |
|---|------|-----------|-------------|-------|
| 6 | Crate scaffold | `fluctara-analytics/` | — | — |
| 7 | Correlation | `correlation.rs` | `intelligence/correlation.py` | ~14 |
| 8 | Sensor fusion | `fusion.rs` | `intelligence/sensor_fusion.py` | ~57 |
| 9 | UCB optimizer | `ucb.rs` | `protocols/adaptive.py` | ~70 |

## Tier 3: Voice (deferred)

| # | Task | Rust file | Python file | Lines |
|---|------|-----------|-------------|-------|
| 10 | Voice analyzer | extend `fluctara-signal` | `voiceai/engine.py` | ~40 |

## Pattern

Each Python module gets `HAS_RUST` fallback:
```python
try:
    from fluctara_engine import RustNewClass
    HAS_RUST_NEW = True
except ImportError:
    HAS_RUST_NEW = False
```

Each commit ships: Rust impl + Rust tests + PyO3 bindings + Python wrapper + Python tests + docs.

## Verification per task

1. `cargo test -p <crate>` — Rust tests pass
2. `cargo clippy -- -D warnings` — zero warnings
3. `maturin develop --release` — PyO3 build
4. `python -m pytest` — both Rust and fallback paths tested
5. `ruff check src/ && ruff format --check src/` — lint clean
