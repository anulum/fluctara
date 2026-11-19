# Fluctara Claim Registry

Every quantitative or qualitative claim this repository makes publicly,
with its source of truth and the command that verifies it. A claim without
a verification path does not belong in README/docs — that is the rule this
registry enforces.

| Claim (where) | Source of truth | Verify with | Last verified |
| --- | --- | --- | --- |
| Seeded, bounded synthetic LIF model; no physiological measurement (LIF API/theory) | `src/fluctara/lif.py`, `src/fluctara/api/v1/lif.py` | `python -m pytest tests/unit/test_lif_neuron.py tests/integration/test_lif_module.py tests/unit/test_startup.py::test_lif_route_import_defers_heavy_stack` | 2026-10-01 |
| Seeded, SHA-256-attested conduction-delayed Kuramoto-Sakaguchi-PRC oscillator model (`fluctara.compiled-kuramoto-sakaguchi-prc` v1.0.0) compiled from an explicitly flagged illustrative 16-parcel prior (`neuro_autonomic_connectome_prior_v1.json`) or caller matrices, with `calibrated: false` on defaults, symmetric `wPLI`/`iCOH` vs directed `PSI` shrinkage, and cross-target `libm` IEEE-754 determinism; mathematical simulation only, not a physiological measurement or clinical treatment (SCPN API/theory) | `fluctara-rs/crates/fluctara-physics/src/compiled_kuramoto.rs`, `src/fluctara/scpn/kuramoto_compiler.py`, `src/fluctara/scpn/data/neuro_autonomic_connectome_prior_v1.json`, `src/fluctara/api/v1/scpn.py`, `src/fluctara/ws/scpn.py` | `cargo test --manifest-path fluctara-rs/Cargo.toml -p fluctara-physics` and `python -m pytest tests/unit/test_kuramoto_compiler.py tests/unit/test_native_export_parity.py tests/integration/test_scpn_routes.py tests/integration/test_ws_scpn.py` | 2026-11-19 |
| Account-owned SQL LIF preferences, exact-seed model export and two-account isolation (neuron-model guide) | `src/fluctara/lif_store.py`, `src/fluctara/api/v1/lif_workspace.py`; sibling app `src/components/neuron-model/Workspace.tsx` | Backend: `python -m pytest tests/unit/test_lif_store.py tests/integration/test_lif_workspace.py`; app: `npm run test:cov:neuron-model` and `npm run test:e2e:neuron-model-real` | 2026-10-01 |
| Reported sleep/dream records; unknown physiological measurements; cue intent without emitted output (sleep API/panel) | `src/fluctara/sleep/observations.py`, `orm_store.py`, `clock_rules.py`, `suite.py`, `src/fluctara/api/v1/sleep.py` | `python -m pytest tests/integration/test_sleep_observation_runtime.py tests/unit/test_sleep_orm.py`; browser job: `python -m pytest tests/e2e/qualify_sleep_observation_panel.py` | 2026-10-02 |
| Codebase counts marked `<!-- metric:NAME -->` in README, ARCHITECTURE, PIPELINE, VALIDATION and the manual's overview pages (test functions per layer, crates, modules, packages, routers, operations, endpoints, Sphinx pages, stores, models, catalogued devices and unqualified adapters, combined coverage floor) and the README version badge | live test and source trees, router registry, `src/fluctara/devices/catalog.py`, `pyproject.toml` (`version`, `[tool.coverage.report] fail_under`) | `python tools/repo_metrics.py --check`; in CI `tests/unit/test_repo_metrics.py::test_repository_documents_match_the_measurement` | continuous (bound 2026-11-18) |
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
