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

CI runs the suite with a per-test limit (`--timeout=30` for the main run). A test
that is still running after 360 s also has the stack of every thread written to
stderr (`faulthandler_timeout` in `pyproject.toml`), so a hang that the per-test
limit cannot interrupt still shows where it is stuck.

By default, each pytest process configures a temporary SQLite database for the
application ORM before collection. Concurrent runs in one checkout use distinct
files, and pytest removes its database when the session ends. An explicit
`FLUCTARA_DB_URL` or `FLUCTARA_ORM_DB_PATH` remains in effect. Give each
concurrent run its own database when supplying an override.
Because that session database outranks `sqlalchemy.url` in
`migrations/env.py`, a migration test builds its configuration with
`tests/alembic_support.alembic_config(url)`, which names the database
through the explicit-URL attribute.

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

`pre-commit install` enables the tracked hooks in `.pre-commit-config.yaml`: ruff, gitleaks, typos, yamllint,
pymarkdown and taplo, at the releases CI runs. The taplo hook uses the `taplo` binary on your PATH (0.10.0, as in CI).

```bash
make preflight    # tools/preflight.py: every CI gate a checkout can run, then the suite
make coverage     # the same, with the suite under CI's 99.73 % unit-lane coverage floor
python tools/preflight.py --no-tests   # the static, documentation and site gates only
```

Preflight runs CI's own commands, so it needs CI's tools: the `docs` extra (`pip install -e ".[all,dev,docs]"`),
`reuse` (`pip install --require-hashes -r requirements-ci-licence-py3.12.txt`), `actionlint` on `PATH`, and `cargo`
for the Rust gates. `tools/audit_ci_command_parity.py` fails when a CI gate command is neither a preflight gate nor
recorded in `tools/ci_command_parity.json` with the reason it runs only in CI (network audits, service containers,
the pull request's base commit, CI's own mounts).

## Keeping ECOSYSTEM.md current

[ECOSYSTEM.md](ECOSYSTEM.md) maps the whole system. Its tables of backend domains, Rust crates,
WebSocket routers and CI workflows are generated from the code, and so are its counts:

```bash
python tools/ecosystem_inventory.py --write
PYTHONPATH=src:. python tools/repo_metrics.py --write
```

Both tools have a `--check` mode, and the unit suite runs it. A new top-level backend package fails
the check until it is placed in a domain in `DOMAINS` in `tools/ecosystem_inventory.py` and described
in the document. When a change alters what a diagram shows (a runtime, store, binding, real-time
channel, CI job or deployment step), update the diagram and its prose in the same commit.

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
