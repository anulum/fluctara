<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Contributing Guide
-->

# Contributing

Thank you for your interest in Fluctara.

## Development setup

Open the repository with **Dev Containers: Reopen in Container** in VS Code,
or run `devcontainer up --workspace-folder .` with a Docker Engine and the
[Development Containers CLI](https://github.com/devcontainers/cli). The container
uses the Python 3.14.11 and Rust 1.101.0 versions used in CI. It installs the
hash-locked Python development packages and exposes the editable backend in
`.venv-devcontainer`. The workspace belongs to the non-root development user.

CI builds this container on every push, runs its post-create command as the
development user and then runs the same checks (job `development-container`).
In a container terminal, run these commands to check the environment.

```bash
fluctara --version
ruff --version
cargo test --locked --manifest-path fluctara-rs/Cargo.toml -p fluctara-types
```

Port 8000 is forwarded when the backend runs with `make serve`. For a local
installation outside the container, use the following commands.

```bash
git clone https://github.com/anulum/fluctara.git
cd fluctara
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,all]"
```

### Optional: Rust Extension

Inside the development container, build and install the native extension from
the repository root with the pinned Maturin.

```bash
maturin develop --release --locked -m fluctara-rs/crates/fluctara-python/Cargo.toml
```

To build outside the container, activate the local Python environment first.

```bash
cd fluctara-rs
cargo build --release
pip install maturin
maturin develop --release -m crates/fluctara-python/Cargo.toml
```

The Python package degrades gracefully without the Rust extension.

## Dockerfile checks

With Hadolint 2.20.0 on `PATH`, run `bash tools/lint_dockerfiles.sh` from the repository root.
CI verifies the Linux x86-64 release checksum before running the same check.
Preflight and CI require both `Dockerfile` and `.devcontainer/Dockerfile` in Git and lint
tracked `Dockerfile`, `Dockerfile.*` and `*.dockerfile` names at any depth, ignoring case.
Even informational findings fail the check. Run `bash tools/test_dockerfile_lint.sh` to verify discovery
and the failure threshold in a temporary Git repository.

## Changelog fragments

Add one `changelog.d/YYYYMMDD_short-slug.md` file for each notable change.
Use the usual file licence header, one level-one heading such as
`# Fixed (2026-12-10 — a concise summary)`, and a Markdown list for the
details. Use a category from Keep a Changelog and the same date in the
filename and heading. Scriv renders it as a level-three heading under
`[Unreleased]`.

The development container already provides Scriv. To preview on a local
checkout, install the same locked tool and run the renderer from the
repository root.

```bash
python -m pip install --require-hashes -r requirements/ci/requirements-ci-changelog-py3.14.txt
python tools/render_changelog.py --check
mkdir -p .tmp
python tools/render_changelog.py > .tmp/CHANGELOG.preview.md
```

The preview places the pending fragments in `[Unreleased]`, newest date first
and in filename order for the same date. For a release, review the preview,
apply the selected entries to `CHANGELOG.md`, and remove the corresponding
fragments in the same release commit.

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

A change in behaviour adds or updates the tests that show it, and a fix adds a test
that fails without it. CI refuses a change that lowers the coverage floor.

CI runs the suite with a per-test limit of ten minutes (`--timeout=600`). It stops a
test that hangs and says nothing about speed: a busy computer must not fail a healthy
test. For the same reason a wait inside a test lasts up to two minutes, and up to five
for another program that has to start. Budgets that measure the product (`perf_budget`,
the benchmarks) keep their own values. A budget in a test is compared with processor
time: `time.thread_time()` for work in the calling thread, `request_cost()` from
`tests/request_cost_support.py` for a request, which runs in other threads and must not
wait for another service either. A test that something does not wait compares no times.
It keeps the cause of the wait in place until the answer has arrived, or gives the wait
a limit far longer than the test's own. A test that is still running after 660 s also
has the stack of every thread written to stderr (`faulthandler_timeout` in
`pyproject.toml`), so a hang that the per-test limit cannot interrupt still shows where
it is stuck.

By default, each pytest process configures a temporary SQLite database for the
application ORM before collection. Concurrent runs in one checkout use distinct
files, and pytest removes its database when the session ends. An explicit
`FLUCTARA_DB_URL` or `FLUCTARA_ORM_DB_PATH` remains in effect. Give each
concurrent run its own database when supplying an override.
Because that session database outranks `sqlalchemy.url` in
`migrations/env.py`, a migration test builds its configuration with
`tests/alembic_support.alembic_config(url)`, which names the database
through the explicit-URL attribute.

### Finding state shared by test files

When a test passes alone, run its shard in the failing order in one Python
process. Load the optional report from the repository root. For example,

```bash
python -m pytest -p tests.module_state tests/unit/test_chronotype.py tests/unit/test_solar_day_and_brac.py
```

The report compares Fluctara globals just before the first setup in each
file and after the last teardown. If a file runs in several groups, each
group gets a separate comparison. A line such as
`test_writer.py  mutated fluctara.protocols.chronotype.MEQ_RANGES` names the
file that changed the table. Run the suspected writer and the failing test
in both orders to check the link. A cache filled on purpose can appear here
too. The report prints no values, leaves state alone and keeps pytest's
exit status. A clean comparison adds no output.

The comparison starts after collection. It tracks additions, removals and
rebindings in already loaded application modules, plus changes inside
built-in lists, tuples, dictionaries and sets, including frozen sets.
It skips newly imported modules, package links and names beginning with
`__`. It records object identities without retaining the objects. Reuse of
an identity and changes inside arbitrary instances can go undetected.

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
python -m pytest tests/integration/test_disposable_runtime_lifecycle.py -q --timeout=600
```

The helper resolves from the verified checkout when a launcher runs by its
absolute file path from the separate application repository. No production
database, authentication implementation or numerical engine is substituted.

## Pre-push Preflight

`pre-commit install` enables the tracked hooks in `.pre-commit-config.yaml`: ruff, gitleaks, typos, yamllint,
pymarkdown, ShellCheck and taplo, at the releases CI runs. The taplo hook uses the `taplo` binary on your PATH (0.10.0, as in CI).

```bash
make preflight    # tools/preflight.py: every CI gate a checkout can run, then the suite
make coverage     # the same, with the suite under CI's 99.85 % unit-lane coverage floor
python tools/preflight.py --no-tests   # the static, documentation and site gates only
```

Preflight runs CI's own commands, so it needs CI's tools: the `docs` extra (`pip install -e ".[all,dev,docs]"`),
the locked Scriv dependencies, `reuse` (`pip install --require-hashes -r requirements/ci/requirements-ci-licence-py3.14.txt`), `actionlint` on `PATH`, and
`cargo` with `cargo-deny` 0.22.3 for the Rust gates. `tools/audit_ci_command_parity.py` requires every CI gate to run
in preflight or have a reason in `tools/ci_command_parity.json`. Some gates need network audits, service
containers, the pull request's base commit or CI mounts.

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

## Runtime test and example checks

Pytest treats warnings as errors. The focused test lane changes the order of
the embed, edge and EDF contract tests and checks their annotated values at runtime.
Pytest prints a seed in its header. Supply that value with
`--randomly-seed=<value>` to reproduce a run.

The development container includes these tools. To run the checks outside
the container, install the native extension and the locked test tools in
the Python 3.14 environment.

```bash
python -m pip install --require-hashes -r requirements/ci/requirements-ci-test-rigour-py3.14.txt
python -m pip check
python -m pytest --randomly-seed=default \
  --typeguard-packages=fluctara.edge_runtime.runtime,fluctara.embed,fluctara.replay.edf \
  --typeguard-collection-check-strategy=ALL_ITEMS --tb=short --timeout=600 \
  tests/unit/test_embed_contract.py tests/unit/test_embed_session.py tests/unit/test_replay_edf.py \
  tests/unit/test_edge_runtime.py::test_real_local_flow_compiles_conditions_syncs_and_deletes
python -m pytest --doctest-modules src/fluctara/replay/edf.py --tb=short --timeout=600
python tools/run_notebook_examples.py
```

The doctest reads the packaged synthetic EDF. The notebook runner uses the
current Python in a temporary directory for the examples and their outputs.

## Python compatibility lanes

Production runs CPython 3.14 and the support policy covers 3.14 and the next
feature release, 3.15. CI measures coverage on 3.14 and runs the full suite on
3.15. The public matrix installs the
hash-locked Linux x86-64 profiles on 3.14 and 3.15, runs the CLI and SDK,
loads the compiled Rust wheel and starts Uvicorn against an isolated SQLite
database. The compatibility probe starts and stops Uvicorn twice in one process
with a fresh directory for each run. Both `/live` and `/ready` must return
HTTP 200 each time. A resource warning during shutdown fails the check,
including when Python reports it through the unraisable exception hook.

At each stable CPython feature release, add a profile when the supported
dependencies and both wheels install and pass the matrix. Use the
[Scientific Python SPEC 0](https://scientific-python.org/specs/spec-0000/)
three-year Python window and two-year core dependency window to review minimum
versions. Supporting the production version and the next one keeps the
number of locks and CI lanes small; when a new feature release becomes
production, the previous one is removed from every lock, lane and document in
the same change. Release and security requirements guide dependency floor
increases with evidence from CI's lowest-direct-dependency lane.

The public matrix also runs the lowest compatible direct dependencies on
CPython 3.14, exercises the SDK and Rust wheel with the GIL disabled on CPython
3.14t, and probes the server and native wheel on Linux ARM64. The free-threaded
lane uses the minimal install because the PostgreSQL binary extra lacks a
compatible wheel. The public Dependency Canary runs Tuesdays at 05:37 UTC
and supports manual dispatch. It resolves the latest compatible dependencies
and reports the separate CPython 3.16 alpha results.
While a dependency has no wheel for the alpha, that lane ends with a warning
that says "Not tested" and names the project. Every other failure is red.

Replay a lane with uv 0.14.0 and the Python interpreter listed in the workflow.
The stable, free-threaded and ARM64 lanes also require Rust 1.101.0.

```bash
mkdir -p .tmp
bash tools/run_python_compatibility.sh lowest "$(command -v python)" .tmp/python-compatibility-lowest
bash tools/run_python_compatibility.sh stable "$(uv python find 3.15.3)" .tmp/python-compatibility-315
```

Use a fresh output directory for each run. Compatibility jobs retain the
interpreter details and the locks used for the run.

### Python dependency groups and locks

`development` includes the PEP 735 `test` and `quality` groups. The `dev`
extra of the package has the same dependency set so existing install commands
continue to work. The CI text locks pin the development, full runtime and Rust
builder dependencies with distribution hashes. Generate a text lock for the
target Python version, then export its Linux x86-64 PEP 751 profile with uv
0.14.0 and Taplo 0.10.0. The 3.15 profile reuses the 3.14 package pins
where applicable.
The default `pylock.toml` targets the production CPython 3.14.

```bash
uv pip compile pyproject.toml --extra dev --extra all --extra rust --generate-hashes \
  --prerelease=if-necessary --constraint requirements/ci/requirements-ci-py3.14.txt \
  --python-version 3.15 --output-file requirements/ci/requirements-ci-py3.15.txt
bash tools/export_python_locks.sh --write
bash tools/export_python_locks.sh --check
uv pip sync --require-hashes pylock.ci-py315.toml
```

Use the last command in a fresh matching virtual environment. When changing a
test or quality dependency, update both its group and the published `dev`
extra.

## Python release candidates

The release-packaging workflow builds the application wheel and both source
distributions twice on separate runners. A private run covers those source
jobs alone. Public runs also build each native wheel twice and require every
distribution to match its independent rebuild byte for byte.

The workflow checks package declarations with
validate-pyproject, renders the descriptions with Twine, and checks wheel
contents. The source job installs the application wheel and exercises its
packaged Alembic migrations. The native jobs use auditwheel and install each
result in the interpreter that matches its wheel tag.

The native build matrix targets glibc 2.39 or newer on Linux x86-64 and
ARM64. It includes stable CPython 3.14 and 3.15 and the CPython 3.14
free-threaded build. The linked ONNX Runtime uses symbols introduced in
glibc 2.38. Ubuntu 24.04 provides the glibc 2.39 build and verification
environment. Each matrix job retains the distributions, checksums and
installation results as workflow artefacts.

Replay the source job with CPython 3.14.11, Rust 1.101.0 and uv 0.14.0 on
Linux x86-64. The source job builds from the Git index. Stage the changes
you intend to package and check them with `git diff --cached`. The build
refuses unstaged changes to tracked files. Untracked and ignored files,
including local wasm-pack output, stay outside the source snapshot.

The engine archive contains a smaller Cargo workspace. A second offline
packaging pass removes lock entries for omitted crates. The job unpacks
the final archive and checks the extension dependency tree with
`cargo tree --frozen` before retaining it.

```bash
mkdir -p .tmp
uv venv --python 3.14.11 .tmp/release-tools
uv pip install --python .tmp/release-tools/bin/python --require-hashes \
  -r requirements/ci/requirements-ci-release-packaging-py3.14.txt -r requirements/ci/requirements-ci-python-matrix-builder.txt
PATH="$PWD/.tmp/release-tools/bin:$PATH" \
  bash tools/run_release_packaging.sh source "$PWD/.tmp/release-tools/bin/python" .tmp/release-candidates
```

For a native replay, run the same command on the corresponding Ubuntu 24.04
architecture with `native` in place of `source`. The native command installs
the pinned CPython interpreters in the output directory. Use a fresh
checkout and output directory for each run. Rust remaps local source and
toolchain paths. The build uses the Git commit time for wheel timestamps,
checks the original RECORD and replaces checkout paths in the embedded
CycloneDX inventory before auditwheel repairs the platform tag.

### Verify release packages

Download the six build artefacts for the same commit into `inputs/`, keeping
each artefact's name as its directory and its `checks/` and `dist/` children
intact. Run `bash tools/compare_release_builds.sh inputs release` from that
checkout with Python 3.14.11. The comparison checks both inventories and
their digests before copying the source job outputs and every native wheel
to a new `release/` directory. Retain all of these files and their
`SHA256SUMS` together.

The release-provenance workflow calls release-packaging on public version
tags in `anulum/fluctara`. The tag must equal `v` followed by the application
version from `pyproject.toml`. An isolated job receives the compared files,
checks their digests and attests them. It has no checkout and starts no tool
that a build produced. The separate release-signatures workflow then takes the
attested files, checks the same digests, signs and verifies each file with
Sigstore and retains the files and bundles as `fluctara-signed-release` for
14 days. Manual dispatch stops after the comparison.
Publishing packages and attaching release assets are separate operations.

The comparison job records the SHA-256 digest of each source inventory
in `SBOM.sha256` and appends the digest of that file to `SHA256SUMS`.
Retain both manifests. Set `SOURCE` to the absolute path of the clean checkout at the verified commit.
Verify the files from a signed run in a clean directory. Obtain `TAG` and
`COMMIT` independently from the approved release record. Use the complete
tag name including `v` and the full commit SHA. Retain the matching
`.sigstore.json` files beside their subjects.

```bash
set -euo pipefail
repo=anulum/fluctara
builder="$repo/.github/workflows/release-packaging.yml"
signer="$repo/.github/workflows/release-signatures.yml"
ref="refs/tags/${TAG:?}"
for file in SHA256SUMS SBOM.sha256 *.whl *.tar.gz; do
  gh attestation verify "$file" --bundle provenance.jsonl --repo "$repo" \
    --signer-workflow "$builder" --source-ref "$ref" \
    --source-digest "${COMMIT:?}" --deny-self-hosted-runners
  python -m sigstore verify identity "$file" \
    --cert-identity "https://github.com/$signer@$ref" \
    --cert-oidc-issuer https://token.actions.githubusercontent.com
done
sha256sum --strict --check SHA256SUMS
manifest="$PWD/SBOM.sha256"
(cd "${SOURCE:?}" && sha256sum --strict --check "$manifest")
```

Version 0.5.0 and the versions before it were signed in the builder workflow.
Set `signer` to the value of `builder` for them.

See the [release evidence procedure](docs/trust/release-evidence.md) for the lifecycle and advisory archive.

Reject a missing subject, a mismatched digest or a signature from another
workflow or ref. A local rebuild establishes byte equality only. Assess
SLSA Build Level 3 against the hosted run, the builder isolation and the
verified provenance for that release.

## Scheduled defensive testing

The public Defensive Testing workflow runs on Thursdays at 06:23 UTC and
supports manual dispatch. It generates bounded examples from the real
Kuramoto compiler and feeds the installed Rust program decoder. The cases
check Python and Rust trajectory agreement for valid unsigned 64-bit seeds
and refusal outside the supported range.

Run the property tests with the native wheel and the pinned qualification
tools installed.

```bash
python -m pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt \
  -r requirements/ci/requirements-ci-defensive-testing-py3.14.txt
PYTHONPATH=src:. python -m pytest -q tools/qualification/test_compiled_decoder_properties.py \
  --hypothesis-show-statistics
```

The mutation job runs Mutmut on the embedded biometric contract and Cargo
Mutants on the Rust configuration validator. Use a disposable checkout for
local replay. The Rust command runs from `fluctara-rs/` with `--in-place`
because crate tests load fixtures from the repository above it.

```bash
mutmut run --max-children 2
mutmut export-cicd-stats
cargo install --locked cargo-mutants --version 27.1.0
(cd fluctara-rs && cargo mutants --in-place --cargo-arg=--locked \
  --package fluctara-types --file 'crates/fluctara-types/src/config.rs' --timeout 40)
python tools/mutation_ratchet.py tools/mutation_baseline.json mutants/mutmut-cicd-stats.json \
  fluctara-rs/mutants.out/outcomes.json
```

Cargo Mutants can return status 2 when mutants survive. The ratchet scores
those survivors from its report. It compares each run with the observed
counts in `tools/mutation_baseline.json`, includes Python mutants with no
covering test among the viable candidates, and reports incomplete results
as errors. Raise the recorded score when broader tests catch additional
mutants.

## API, imports and quality ratchets

The static workflow compares the Python public API against the pull request's
target commit or the preceding push. The public CI window runs the same check
across every default-feature Rust library crate. Pass the same Git revision as
`API_BASE` to reproduce the comparison locally.

`tools/check_python_api.py` runs Griffe and fails on every removed or changed
public name. A name, a parameter or a base class that was removed on purpose needs
an entry with its reason in `tools/python_api_removals.toml`, in the same commit as the
removal. The release that ships the removals empties that list.

```bash
python -m pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt \
  -r requirements/ci/requirements-ci-quality-ratchets-py3.14.txt
python tools/check_python_api.py "$API_BASE"
(cd fluctara-rs && python ../tools/check_rust_semver.py --baseline-rev "$API_BASE")
(cd src && PYTHONPATH=. lint-imports ../pyproject.toml --no-cache)
python tools/check_complexity.py
interrogate --config pyproject.toml src/fluctara
interrogate --config pyproject.toml --fail-under 100 src/fluctara/commerce
interrogate --config pyproject.toml --fail-under 100 src/fluctara/devices
interrogate --config pyproject.toml --fail-under 100 src/fluctara/middleware
interrogate --config pyproject.toml --fail-under 100 src/fluctara/ops
interrogate --config pyproject.toml --fail-under 100 src/fluctara/privacy
interrogate --config pyproject.toml --fail-under 100 src/fluctara/ws
interrogate --config pyproject.toml --fail-under 100 src/fluctara/audio
```

CI pins Cargo SemVer Checks to 0.52.0. Its `--workspace` option skips every
crate with `publish = false`, which is all of ours, so
`tools/check_rust_semver.py` names each library crate that exists at the base and
fails unless the report shows every one of them checked. It reads the library
crates of both revisions from `cargo metadata`, the base's from its own copy of
the workspace. A crate added since the
base is listed and not compared; a crate removed since the base fails the check.
A deliberate breaking change to a crate's public API needs a new version of
that crate in its `Cargo.toml`. Import Linter checks that the canonical
encoding, contract, embedded SDK and entrainment packages stay independent
of the service entry points and persistence. The complexity audit reports new
functions above ten or existing functions above their recorded scores. Use
`python tools/check_complexity.py --measure` to review a fresh measurement and
lower recorded limits as functions improve.

The audio package requires 100% docstring coverage, including the signal
analysis and rendering helpers.

Interrogate counts private and public definitions across the production
Python package. The package floor (92.666988%) rises after verified main runs.
The commerce, devices, middleware, ops, privacy and WebSocket packages must
stay at 100%. The native documentation audit also tracks the absolute public
docstring debt.

## Dependency and unused-code reports

The public Dependency Review workflow runs on Wednesdays at 05:49 UTC and
supports a manual run. It saves Deptry and Vulture reports for the Python
production package and a Cargo Machete report for the Rust workspace.
Findings are review inputs. A failed scanner remains visible in its workflow
and diagnostic logs.

Set `REVIEW_DIR` to a writable directory for the reports. Use CPython 3.14.11
and Cargo Machete 0.10.1 for the same tool versions as CI.

```bash
python -m pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt \
  -r requirements/ci/requirements-ci-dependency-review-py3.14.txt
bash tools/run_dependency_review.sh python "$REVIEW_DIR"
bash tools/run_dependency_review.sh rust "$REVIEW_DIR"
```

Check reported imports against installed extras, transitive compatibility
floors and dynamically loaded entry points before proposing a removal.
Check Rust findings against Cargo metadata, enabled features and native
consumers. The scan commands leave source and dependency declarations intact.

The Cargo workspace forbids unsafe Rust in inheriting crates. Packages that
need allocator instrumentation or a native C boundary deny unsafe Rust by
default and allow it within the explicitly marked files and modules.

## Scheduled Rust validation

The public Rust Validation workflow runs Fridays at 06:11 UTC and supports
manual runs. It checks the declared Rust 1.98.0 minimum, workspace feature
combinations, Miri, Kani, Cargo Careful, and the address, undefined-behaviour
and thread sanitisers. The Loom check explores call orders through the actual
UniFFI closed-loop engine with its mutex replaced only in the model build.
The same test uses native threads in the ThreadSanitizer build.

Use nightly-2026-12-06 with `miri`, `rust-src` and `llvm-tools` for the nightly
checks. The workflow pins the separate Kani and Cargo tool versions.
ThreadSanitizer needs a runner that supports its shadow-memory layout. The
full default-feature coverage run uses an x86-64 runner with AVX2 for the
native ONNX Runtime tests.
Set `REVIEW_DIR` to a writable directory for local output.

```bash
rustup run nightly-2026-12-06 bash tools/run_rust_validation.sh miri "$REVIEW_DIR"
rustup run nightly-2026-12-06 bash tools/run_rust_validation.sh loom "$REVIEW_DIR"
rustup run nightly-2026-12-06 bash tools/run_rust_validation.sh coverage "$REVIEW_DIR"
rustup run 1.98.0 bash tools/run_rust_validation.sh msrv "$REVIEW_DIR"
```

The LLVM JSON report counts covered and total lines and branches. Compare
both ratios with `tools/rust_coverage_floor.json` and raise a floor when
the same test profile measures an improvement. The Miri and Cargo Careful
lanes exercise the public FFT plans. The C sanitiser harness exercises the
compiled host ABI.

## Documentation checks

Use the hash-locked documentation and versioning environments when building
release documentation. The local version build takes the version, a new output
directory and an optional bundle of the published versions. It produces
`site/manual/` with a stable version and a `latest` alias.

```bash
python -m pip install --require-hashes -r requirements/ci/requirements-ci-docs-versioning-py3.14.txt
bash tools/install_manual_assets.sh
bash tools/publish_manual_branch.sh previous build/published-manual.bundle
bash tools/build_versioned_manual.sh "$VERSION" "build/manual-release-$VERSION" build/published-manual.bundle
```

Leave the last argument out while no version is published. A release tag runs the
same steps in `.github/workflows/manual.yml`, which adds the version to the
`gh-pages` branch below `manual/`. A published version is final.

The published pages load nothing from another host: `install_manual_assets.sh`
fetches the pinned MathJax once per build, and the theme uses the reader's own
fonts. The browser check fails when a page of the manual or the website asks
another host for a file, or when a formula is not rendered.

The documentation preflight builds the manual and Sphinx reference and checks
the resulting links, prose and representative browser accessibility routes.
Install Chromium with `python -m playwright install chromium` in the browser
environment. The browser lets the navigation finish moving at
320, 390 and 1280 CSS pixels. At each width, `overflow_px` gives the distance
the whole page scrolls sideways. Any positive value fails the check. Wide
tables and code blocks can still scroll within their own bounds. The
accessibility checks run at 320 and 1280 pixels. The report gives the
width of each finding in `viewport_px` and separates violations from
findings that need manual review.

The Sphinx reference checks the SHA-256 digests in
`docs/sphinx/_intersphinx/SHA256SUMS` before loading the four local inventories.
The links in the output still point to the publishers. A missing file or a
digest mismatch stops the build. Check the file against Git before renewing it.

Once a month, use curl and the Sphinx environment to refresh the inventories.
Run these commands from the repository root with network access for the first
command only.

```bash
python tools/sphinx_inventories.py --refresh
python tools/sphinx_inventories.py
python -m sphinx -E -W --keep-going -b html docs/sphinx build/sphinx
git diff -- docs/sphinx/_intersphinx
```

The refresh checks each project's name, format, compressed data and a class
entry before replacing any files. Review the changed digests, the inventory
versions and the credits in `NOTICE.md` and `REUSE.toml`. Commit the inventories
and their digests together.

The HTTP hyperlink audit uses a one-day local cache and reports upstream errors.
GitHub links to private repositories require public visibility during the audit.
The offline rendered-link check continues to run during private work.

```bash
python tools/check_docs_links.py --root build --site docs/site --cache build/docs-link-cache \
  --lychee build/docs-tools/lychee --external-report build/docs-external-links.json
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
