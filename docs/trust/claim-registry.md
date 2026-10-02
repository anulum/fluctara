# Fluctara Claim Registry

Every quantitative or qualitative claim this repository makes publicly,
with its source of truth and the command that verifies it. A claim without
a verification path does not belong in README/docs — that is the rule this
registry enforces.

| Claim (where) | Source of truth | Verify with | Last verified |
| --- | --- | --- | --- |
| Seeded, bounded synthetic LIF model; no physiological measurement (LIF API/theory) | `src/fluctara/lif.py`, `src/fluctara/api/v1/lif.py` | `python -m pytest tests/unit/test_lif_neuron.py tests/integration/test_lif_module.py tests/unit/test_startup.py::test_lif_route_import_defers_heavy_stack` | 2026-10-01 |
| Account-owned SQL LIF preferences, exact-seed model export and two-account isolation (neuron-model guide) | `src/fluctara/lif_store.py`, `src/fluctara/api/v1/lif_workspace.py`; sibling app `src/components/neuron-model/Workspace.tsx` | Backend: `python -m pytest tests/unit/test_lif_store.py tests/integration/test_lif_workspace.py`; app: `npm run test:cov:neuron-model` and `npm run test:e2e:neuron-model-real` | 2026-10-01 |
| Reported sleep/dream records; unknown physiological measurements; cue intent without emitted output (sleep API/panel) | `src/fluctara/sleep/observations.py`, `orm_store.py`, `clock_rules.py`, `suite.py`, `src/fluctara/api/v1/sleep.py` | `python -m pytest tests/integration/test_sleep_observation_runtime.py tests/unit/test_sleep_orm.py`; browser job: `python -m pytest tests/e2e/qualify_sleep_observation_panel.py` | 2026-10-02 |
| "10,712 tests (10,102 Python + 610 Rust)" (README) | live test tree | `python tools/repo_metrics.py` | 2026-07-26 |
| "16 Rust crates" (README) | `fluctara-rs/crates/` | `ls fluctara-rs/crates \| wc -l` | 2026-07-12 |
| "176 REST routers + 15 WebSocket routers" (README) | live router registry | `python tools/repo_metrics.py` (introspects the registry, not grep) | 2026-07-26 |
| "2,091 REST operations" (README) | live router registry | `python tools/repo_metrics.py` | 2026-07-26 |
| "96% coverage gate in CI" (README) | `.github/workflows/ci.yml` | `grep fail-under .github/workflows/ci.yml` | 2026-07-26 |
| "596 Python modules across 79 packages" (README) | source tree | `python tools/repo_metrics.py` | 2026-07-26 |
| "30 catalogued device types (4 with an unqualified local adapter)" (README) | `src/fluctara/devices/catalog.py` | `python -c "from fluctara.devices.catalog import DEVICE_CATALOG as c; print(len(c), sum(i.server_connectable for i in c.values()))"` (prints `30 4`) | 2026-09-15 |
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
