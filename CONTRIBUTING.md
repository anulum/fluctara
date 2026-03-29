<!--
SPDX-License-Identifier: AGPL-3.0-or-later | Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Contributing Guide
-->

# Contributing

Thank you for your interest in Fluctara.

## Dev Setup

```bash
git clone https://github.com/anulum/fluctara.git
cd fluctara
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,all]"
```

### Optional: Rust Extension

```bash
cd fluctara-rs
cargo build --release
pip install maturin
maturin develop --release -m crates/fluctara-python/Cargo.toml
```

The Python package degrades gracefully without the Rust extension.

## Running Tests

```bash
# Python
pytest tests/ --tb=short -q

# Rust
cd fluctara-rs && cargo test --all

# Linting
ruff check src/ tests/
ruff format --check src/ tests/
```

## Pre-push Preflight

```bash
make preflight    # format + lint + cargo test + pytest
make coverage     # pytest with 90% coverage gate
```

## Commit Style

Imperative mood, under 72 characters. Prefix with type:

- `feat:` — new feature
- `fix:` — bug fix
- `docs:` — documentation only
- `test:` — test additions/fixes
- `refactor:` — no behaviour change
- `ci:` — CI/CD changes

## Licensing

This project is dual-licensed:

- **Open source:** [GNU AGPL v3.0-or-later](LICENSE)
- **Commercial:** Contact [protoscience@anulum.li](mailto:protoscience@anulum.li)

By contributing, you agree that your contributions are licensed under the same terms.

## Reporting Issues

Use [GitHub Issues](https://github.com/anulum/fluctara/issues). For security vulnerabilities, see [SECURITY.md](SECURITY.md).
