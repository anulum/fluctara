# Validation

## Test Matrix

Counts are test-function definitions, regenerated with
`python tools/repo_metrics.py` (2026-07-26); pytest collects more at runtime
through parametrisation.

| Suite | Count | Scope |
|-------|------:|-------|
| Python unit | 4,690 | `pytest tests/unit/` across 286 files |
| Python integration | 5,261 | `pytest tests/integration/` across 324 files |
| Python e2e | 151 | `pytest tests/e2e/` across 3 files — full-stack API flows plus a Playwright browser smoke (the browser part self-skips where Playwright is not installed) |
| Rust | 610 | `cargo test --all` in `fluctara-rs/` |
| **Total** | **10,712** | |

CI runs the whole Python suite (unit + integration + e2e) as a plain
full-suite pass on Python 3.11 and 3.13, and on 3.12 as a three-way sharded
coverage run whose partials are combined and gated at 96 %; the whole suite
runs once more on 3.12 with the compiled Rust extension; Rust tests run on
Ubuntu stable.

## CI Validation Gates

All gates must pass before merge to main.

| Gate | Job | What it enforces |
|------|-----|------------------|
| ruff check | `python` | `ruff check src/ tests/` |
| ruff format | `python` | `ruff format --check src/ tests/` |
| pytest + coverage | `coverage` / `coverage-gate` | three Python 3.12 shards combine before `coverage report --fail-under=96`; Python 3.11/3.13 run the plain suite |
| mypy (strict) | `mypy` | `mypy src/fluctara/ --ignore-missing-imports` |
| pip-audit | `security-python` | Python dependency security scan |
| bandit | `security-python` | `bandit -r src --severity-level medium` |
| cargo fmt | `rust` | `cargo fmt --all -- --check` |
| cargo clippy | `rust` | `cargo clippy --all-targets -- -D warnings` |
| cargo test | `rust` | `cargo test --all` |
| Rust-path suite | `python-with-rust` | full pytest suite against the maturin-built extension |
| cargo-audit | `security-rust` | Rust dependency security scan (ignoring yanked) |

Dependency installs in every Python job are hash-locked
(`pip install --require-hashes -r requirements-ci-py3.1X.txt`).

## Disposable browser fixture lifetime

`tests/integration/test_disposable_runtime_lifecycle.py` launches the actual
Findings, Progress, neuron-model, Learn and visual APIs in separate processes.
Authenticated domain reads precede both SIGTERM and SIGINT. The tests require
owned bootstrap/SQLite state to disappear, preserve unrelated evidence, refuse
existing bootstrap files and unwind a real port-conflict startup failure.
The integration-runtime CI category measures statement and branch coverage of
`tests/e2e/disposable_runtime.py` at 100%, using actual child-process traces.
This qualifies fixture resource ownership and graceful shutdown; it does not
qualify forced-kill cleanup, physical devices or emitted visual timing.

## Rust-Python Bridge

Built with maturin. The `python-with-rust` CI job builds the extension with
`maturin develop --release` and runs the whole suite (minus e2e) against it —
the production configuration, not a keyword subset.

---

© 1996–2026 Miroslav Šotek. All rights reserved.
