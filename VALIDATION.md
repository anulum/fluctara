# Validation

## Test Matrix

| Suite | Count | Scope |
|-------|------:|-------|
| Python unit | 3,330 | `pytest tests/unit/` across 152 files |
| Python integration | 1,070 | `pytest tests/integration/` across 16 files |
| Python e2e | 140 | `pytest tests/e2e/` across 2 files |
| Rust | 412 | `cargo test --all` in `fluctara-rs/` |
| **Total** | **4,952** | |

CI runs tests on Python 3.11, 3.12, 3.13 (Ubuntu) and Rust on Ubuntu.

## CI Validation Gates

All gates must pass before merge to main.

| Gate | Workflow | What it enforces |
|------|----------|------------------|
| ruff check | `ci.yml` | `ruff check src/ tests/` |
| ruff format | `ci.yml` | `ruff format --check src/ tests/` |
| pytest + coverage | `ci.yml` | `pytest --cov-fail-under=90` on Python 3.11/3.12/3.13 |
| mypy | `ci.yml` | `mypy src/fluctara/ --ignore-missing-imports` (strict) |
| cargo fmt | `ci.yml` | `cargo fmt --all -- --check` |
| cargo clippy | `ci.yml` | `cargo clippy --all-targets -- -D warnings` |
| cargo test | `ci.yml` | `cargo test --all` |
| pip-audit | `ci.yml` | Python dependency security scan |
| cargo-audit | `ci.yml` | Rust dependency security scan (ignoring yanked) |

## Rust-Python Bridge

Built with maturin. The `python-with-rust` CI job builds the extension and runs Rust-path tests.

---

© 1996–2026 Miroslav Šotek. All rights reserved.
