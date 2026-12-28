# Validation

## Test Matrix

Counts are test-function definitions measured by `python tools/repo_metrics.py --write`
(`--check` and a unit test fail when one drifts; counts of 100 or more are lower bounds
at two significant digits); pytest collects more at runtime through parametrisation.

| Suite | At least | Scope |
|-------|------:|-------|
| Python unit | <!-- metric:python_tests_unit -->10,000+<!-- /metric --> | `pytest tests/unit/` |
| Python integration | <!-- metric:python_tests_integration -->8,200+<!-- /metric --> | `pytest tests/integration/` |
| Python e2e | <!-- metric:python_tests_e2e -->320+<!-- /metric --> | `pytest tests/e2e/` — full-stack API flows plus a Playwright browser smoke (the browser part self-skips where Playwright is not installed) |
| Python, other | <!-- metric:python_tests_other -->15<!-- /metric --> | top-level test modules and support modules under `tests/` |
| Rust | <!-- metric:rust_tests -->1,200+<!-- /metric --> | `cargo test --all` in `fluctara-rs/` |
| **Total** | **<!-- metric:total_tests -->20,000+<!-- /metric -->** | |

CI runs the whole Python suite (unit + integration + e2e) as a plain
full-suite pass on Python 3.15, and on 3.14 as a fourteen-way sharded
coverage run whose partials are combined and gated at <!-- metric:coverage_floor -->100.00 %<!-- /metric -->; the whole suite
runs once more on 3.14 with the compiled Rust extension; Rust tests run on
Ubuntu stable.

## CI Validation Gates

All gates must pass before merge to main.

| Gate | Job | What it enforces |
|------|-----|------------------|
| ruff check | `python-lint` | `ruff check src/ tests/ tools/ scripts/ benchmarks/ examples/ validation/` |
| ruff format | `python-lint` | `ruff format --check` on the same directories |
| pytest + coverage | `coverage` / `coverage-gate` | fourteen Python 3.14 shards and three runtime producers combine before the coverage floor; Python 3.15 runs the plain suite in eight shards |
| Non-compliant files list | `python-gates` (tool at 100 % coverage); `coverage-gate` keeps `coverage-combined-json` | `tools/non_compliant_files.py` lists, from measurements, every file with statements or branches the combined run misses, source modules no end-to-end run exercises, undocumented public items (ruff `D1`) and suppression or exclusion markers; every publication refreshes the list |
| mypy (strict) | `mypy` | `mypy --strict src/fluctara/ tests benchmarks examples validation` |
| pip-audit | `security-python` | Python dependency security scan |
| bandit | `security-python` | `bandit -r src --severity-level medium` |
| cargo fmt | `rust-lint` | `cargo fmt --all -- --check` |
| cargo clippy | `rust-lint` | `cargo clippy --all-targets -- -D warnings` |
| cargo test | `rust` | `cargo test --all` |
| Rust-path suite | `python-with-rust-suite (0–7)` | full pytest suite against the shared maturin-built extension, eight module shards |
| cargo-audit | `security-rust` | Rust dependency security scan (ignoring yanked) |
| gitleaks | `secret-scan` | whole-history secret scan (v8.30.1, `.gitleaks.toml`, reviewed `.gitleaksignore`) and a planted-secret negative control |

Dependency installs in every Python job are hash-locked
(`pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt`).

## Disposable browser fixture lifetime

`tests/integration/test_disposable_runtime_lifecycle.py` launches the actual
Findings, Progress, neuron-model, Learn and visual APIs in separate processes.
Authenticated domain reads precede both SIGTERM and SIGINT. The tests require
owned bootstrap/SQLite state to disappear, preserve unrelated evidence, refuse
existing bootstrap files and unwind a real port-conflict startup failure.
The integration-runtime CI category measures statement and branch coverage of
`tests/e2e/disposable_runtime.py` at 100%, using actual child-process traces.
This qualifies fixture resource ownership and graceful shutdown; it does not
qualify forced-kill cleanup, physical devices or emitted visual timing.

## Rust-Python Bridge

Built with maturin. The `native-runtime` CI job builds the extension wheel with
`maturin build --release --locked` and the host-core artefacts once. The
`python-with-rust` job and the eight `python-with-rust-suite` shards install those
exact files (checked against `SHA256SUMS`). The shards run the whole suite,
e2e included, against the extension — the production configuration, not a
keyword subset. Every test module runs in exactly one shard.

`tools/ci_test_shards.py` plans the shards of every lane (Python 3.15, the
3.14 coverage run and the Rust path) from one inventory of the test modules. It
places the longest modules first on the least loaded shard, using the durations
the JUnit reports of the last push to main recorded; a module with no record yet
counts at the median, and a lane with no record falls back to an even round-robin
split. A module that no longer exists drops out of the record. Each new measurement
is averaged with the old value to damp one noisy run, except when a module's time
moves by a factor of two or more and by at least 30 seconds: a split or rewritten
module then takes its new time at once instead of halving the old one run by run.
When the slowest
shard's projected time passes 15 minutes, the plan warns with the shard count that
would fit and names the module that dominates it, so the matrix can grow with the
suite.

Every test module must stop the threads it starts: `tests/conftest.py` fails a module that
leaves a thread running project code. Each suite shard also writes `threads-<shard>.jsonl`
into its shard report artefact, a report-only record of the CPU time every live thread used
during each module.

---

© 1996–2026 Miroslav Šotek. All rights reserved.
