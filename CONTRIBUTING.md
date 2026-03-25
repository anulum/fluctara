# Contributing to Fluctara

## Before You Start

1. Read `CLAUDE.md` for architecture and conventions
2. Read the Anti-Slop Code Policy in the GOTM monorepo `CLAUDE.md`

## Development Setup

```bash
# Python
pip install -e ".[dev,all]"

# Pre-commit hooks (ruff lint + format)
pip install pre-commit
pre-commit install

# Rust
cd fluctara-rs
cargo build

# Rust extension (PyO3)
maturin build --release -m crates/fluctara-python/Cargo.toml
pip install target/wheels/fluctara_python-*.whl --force-reinstall --no-deps
```

## Preflight (run before every commit)

```bash
# Lint
ruff check src/ tests/
ruff format src/ tests/

# Rust
cd fluctara-rs
cargo fmt --all -- --check
cargo clippy --all-targets -- -D warnings
cargo test --all

# Python tests
pytest tests/ --tb=short -q
```

## Commit Convention

- `feat:` — new feature
- `fix:` — bug fix
- `docs:` — documentation only
- `refactor:` — no behavior change
- `test:` — test additions/fixes
- `ci:` — CI/CD changes

All commits must include:
```
Co-Authored-By: Arcane Sapience <protoscience@anulum.li>
```

## File Headers

Every `.py` file:
```python
# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
```

Every `.rs` file: same header with `//` comments.

## Code Quality

- Python: ruff lint + format, mypy strict, 90%+ coverage target
- Rust: clippy zero-warnings, cargo fmt, criterion benchmarks
- No narration comments, no buzzword names, no over-engineering
- Comments only for paper citations, non-obvious assumptions, or `TODO(gh-ISSUE):`
