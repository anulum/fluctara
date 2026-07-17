# Validation

## Test Matrix

Counts are test-function definitions, regenerated with
`python tools/repo_metrics.py` (2026-07-17); pytest collects more at runtime
through parametrisation.

| Suite | Count | Scope |
|-------|------:|-------|
| Python unit | 4,321 | `pytest tests/unit/` across 247 files |
| Python integration | 5,199 | `pytest tests/integration/` across 316 files |
| Python e2e | 149 | `pytest tests/e2e/` across 3 files — Playwright browser tests against a running stack, excluded from CI |
| Rust | 610 | `cargo test --all` in `fluctara-rs/` |
| **Total** | **10,279** | |

CI runs the Python suite (unit + integration) on Python 3.11, 3.12 and 3.13
(Ubuntu), and again on 3.12 with the compiled Rust extension; Rust tests run
on Ubuntu stable.

## CI Validation Gates

All gates must pass before merge to main.

| Gate | Job | What it enforces |
|------|-----|------------------|
| ruff check | `python` | `ruff check src/ tests/` |
| ruff format | `python` | `ruff format --check src/ tests/` |
| pytest + coverage | `python` | `pytest --cov-fail-under=90` on Python 3.11/3.12/3.13 |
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

## Rust-Python Bridge

Built with maturin. The `python-with-rust` CI job builds the extension with
`maturin develop --release` and runs the whole suite (minus e2e) against it —
the production configuration, not a keyword subset.

---

© 1996–2026 Miroslav Šotek. All rights reserved.
