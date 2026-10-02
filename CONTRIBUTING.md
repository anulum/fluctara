<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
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

## Disposable browser APIs

The Findings, Progress, neuron-model, Learn and visual browser launchers in
`tests/e2e/serve_*_runtime.py` use the real application with isolated stores.
Supply an unused `--state` path below ignored browser output and, optionally,
an unused loopback `--port`. Existing bootstrap paths are refused without
overwriting them. Session files are mode `0600`; flush the returned state stream
before starting HTTP when extending a launcher.

`tests.e2e.disposable_runtime.disposable_runtime(state, prefix=...)` owns only
its exclusively created bootstrap file and temporary directory. Normal return,
startup failure and graceful SIGTERM/SIGINT remove those resources and restore
the previous signal handlers. A moved or replaced bootstrap path remains with
its new owner. The actual Uvicorn server completes its graceful
shutdown first. SIGKILL or power loss cannot execute cleanup; verify exact
process and fixture ownership before manually removing any residue. Logs,
traces and pre-existing evidence remain outside this lifetime.

Run the real subprocess/HTTP lifecycle qualification with:

```bash
python -m pytest tests/integration/test_disposable_runtime_lifecycle.py -q --timeout=180
```

The helper resolves from the verified checkout when a launcher runs by its
absolute file path from the separate application repository. No production
database, authentication implementation or numerical engine is substituted.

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
