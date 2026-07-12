# Fluctara Claim Registry

Every quantitative or qualitative claim this repository makes publicly,
with its source of truth and the command that verifies it. A claim without
a verification path does not belong in README/docs — that is the rule this
registry enforces.

| Claim (where) | Source of truth | Verify with | Last verified |
| --- | --- | --- | --- |
| "9,674 tests (9,129 Python + 545 Rust)" (README status line + badge) | live test tree | `python tools/repo_metrics.py` | 2026-07-12 (stamped in README) |
| "16 Rust crates" (README) | `fluctara-rs/crates/` | `ls fluctara-rs/crates \| wc -l` | 2026-07-12 |
| "175 REST routers + 15 WebSocket routers" (README) | live router registry | `python tools/repo_metrics.py` (introspects the registry, not grep) | 2026-07-12 |
| "2,150 versioned REST operations" (README) | OpenAPI schema | `python -c "from fluctara.server import create_app; print(sum(len(m) for m in [[k for k in p if k in ('get','post','put','delete','patch')] for p in create_app().openapi()['paths'].values()]))"` | 2026-07-12 |
| "90% coverage gate in CI" (README) | `.github/workflows/ci.yml` | `grep cov-fail-under .github/workflows/ci.yml` | 2026-07-12 |
| "555 Python modules across 75 packages" (README) | source tree | `python tools/repo_metrics.py` | 2026-07-12 |
| "30+ device integrations" (README) | `src/fluctara/devices/` adapters | `python tools/repo_metrics.py` | 2026-07-12 |
| "not FDA-cleared, CE-marked, or intended to diagnose/treat" (README Disclaimer) | regulatory fact | standing disclaimer — no clearance has been sought or granted | standing |
| Scientific/physiological method claims (docs/sphinx/theory) | cited literature + `VALIDATION.md` | per-feature references in `feature-reference.rst`; validation oracles in `validation/` | rolling |
| Benchmark/performance statements | committed benchmark scripts + JSON results only | `benchmarks/` — policy: no benchmark number may appear in docs without a committed script + result artefact | standing policy |
| SBOM completeness (this bundle) | committed lockfiles | recipes in [sbom/README.md](sbom/README.md); Python SBOM regenerates from `docs/trust/sbom/requirements-runtime-py3.12.txt`, Rust from `Cargo.lock` | 2026-07-12 |
| "anonymous → 401 on per-user surfaces" (threat model) | authz test suites | `pytest tests/integration -k authz` | 2026-07-12 |

## Maintenance rules

1. README counts are regenerated only by `python tools/repo_metrics.py` —
   never hand-edited (the README states its own regeneration stamp).
2. A new public claim lands in the same commit as its registry row.
3. A claim that can no longer be verified is removed from the public doc,
   not defended.
4. Superlatives ("unprecedented", "world-class", "state-of-the-art") are
   banned in tracked files — this registry holds factual claims only.
