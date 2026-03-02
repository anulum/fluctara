# Fluctara — Agent Policy

Fluctara is a Rust-first audio entrainment engine with a thin Python API layer. It generates personalized binaural/isochronic audio protocols based on SCPN physics, biometric feedback, and clinical parameters.

## Repository Map

| Repo | Purpose | Visibility |
|------|---------|------------|
| `anulum/fluctara` (this repo) | Engine + API + static site (`docs/site/`) | Public |
| `anulum/fluctara.com` | SvelteKit web platform (auth, billing, dashboard, session player) | Private |

The static site at `docs/site/` deploys to `fluctara.com` via GitHub Pages. The SvelteKit app in `fluctara.com` is the authenticated product frontend (not yet deployed to production).

## Anti-Slop Policy

The GOTM monorepo Anti-Slop Policy applies in full. No narration comments, no buzzword names, no over-engineering, no AI tells in prose. See `aaa_God_of_the_Math_Collection/CLAUDE.md` for the complete policy.

## Architecture

- **Rust workspace** (`fluctara-rs/`): all computation — audio synthesis, SCPN physics, signal processing, closed-loop control
- **Python package** (`src/fluctara/`): FastAPI server, API routes, device integrations, orchestration
- **PyO3 bridge** (`fluctara-python` crate): Rust→Python FFI via maturin
- Domain-driven package layout — no "phase" numbering anywhere

## Conventions

- Python: ruff for linting, mypy strict, pytest with 90%+ coverage
- Rust: clippy zero-warnings, criterion benchmarks, property-based tests
- API: versioned (`/api/v1/`), Pydantic models for request/response
- All external dependencies degrade gracefully when absent

## Licensing

The entire repository is licensed under AGPL-3.0-or-later (see root `LICENSE`). Commercial licensing is available for proprietary use.

All Python source files use the same dual-license header:
```
# License: GNU AGPL v3 | Commercial licensing available
```

Do not use `SPDX-License-Identifier: Proprietary` in any file. The root LICENSE governs.

## Session Logs & Handovers

All session logs go in the GOTM monorepo at `.coordination/sessions/CCW/`. Never place them in this repo.
