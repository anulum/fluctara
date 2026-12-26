<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Runtime dependency inventories
-->

# Fluctara SBOMs (CycloneDX)

Committed software bills of materials for the backend, regenerable from
committed inputs.

| Artefact | Scope | Spec | Generated from |
| --- | --- | --- | --- |
| `fluctara-python-runtime.cdx.json` | Python runtime dependency set — what production installs: `deploy/setup.sh` and `deploy/update.sh` install exactly this lock with `--require-hashes`, then the project with `--no-deps`; resolved for CPython 3.14/linux | CycloneDX 1.6 | `requirements-runtime-py3.14.txt` (committed alongside, hash-pinned) |
| `rust/<crate>.cdx.json` (one file per workspace member) | Per-crate dependency graph of the Rust workspace, path-neutral and reproducible | CycloneDX 1.3 (cargo-cyclonedx 0.5.10) | `fluctara-rs/Cargo.lock` (committed) |

CI-environment inventories (runtime + dev/test toolchain) are the
hash-locked `requirements/ci/requirements-ci-py3.{14,15}.txt` files.
CI installs them with `--require-hashes` and uses them as the source for
the CI SBOMs. The security job's installer and auditor
(`pip`, `pip-audit` and its dependencies) come from
`requirements/ci/requirements-ci-audit-py3.14.txt`, so the auditor is hash-pinned like the
locks it audits.

## Regeneration

```bash
# Install the pinned generators inside this project's virtual environment:
.venv/bin/python -m pip install "uv==0.14.0" "cyclonedx-bom==9.0.2"

# Generate both Python artefacts, then validate their full parity:
.venv/bin/python tools/runtime_sbom.py generate

# Check committed artefacts without network access or regeneration:
.venv/bin/python tools/runtime_sbom.py check

# Rust per-crate SBOMs with the pinned cargo-cyclonedx 0.5.10 on PATH
# (cargo install cargo-cyclonedx --version 0.5.10 --locked):
.venv/bin/python tools/rust_sbom.py generate

# Check the committed Rust SBOMs without running cargo:
.venv/bin/python tools/rust_sbom.py check
```

`cargo cyclonedx` names each workspace crate by a `path+file://` package ID that
embeds the absolute checkout directory, and stamps every run with a time and a
random serial number. `tools/rust_sbom.py generate` runs it, rewrites the
checkout prefix to `path+file://fluctara-rs`, drops the timestamp and serial
number, and moves each SBOM here, so two runs on any checkout give the same
bytes and no internal path is published. `check`, and the drift gate
`tests/unit/test_rust_sbom.py`, refuse an SBOM with an absolute path or run
identity, another generator version, a crate version absent from
`fluctara-rs/Cargo.lock`, a missing workspace member, or a workspace crate whose
listed dependencies differ from its `Cargo.toml`.

The Python generator pins its own tool versions, resolves for CPython 3.14,
hash-pins every distribution, and requests reproducible CycloneDX 1.6 output.
It validates direct-dependency coverage, package/version/hash parity, component
references, generator versions, and reproducibility metadata before replacing
either committed artefact. `tests/unit/test_runtime_sbom.py` is the automatic
drift gate.

Regenerate on: any runtime dependency change and any `fluctara-rs/Cargo.lock` change (same commit), and at every release.

## Python lock maintenance

Dependabot does not update the root Python locks (they are `uv pip compile`
output it cannot rewrite), and CI's `pip-audit` runs only when a push reaches
the hosted runners. The locks are therefore maintained by hand:

- **Owner:** the FLUCTARA project manager seat.
- **Same day:** when `pip-audit` reports a finding, locally or in CI, re-run the
  affected lock's recorded command with the fixed version allowed, then audit again.
- **Before every push:** compare every pin of the repository with the newest
  release at its source: Python and Rust locks, hooks, the tools the workflows
  install, Actions and base images. Raise what is behind, or write down which
  package holds it back.
- **For every raise:** re-run every lock's recorded command with
  `--upgrade` added (without it uv keeps the pins already in the output file;
  uv leaves the flag out of the header), audit every lock locally, regenerate
  the runtime SBOM, and land the result as one commit through the normal gates.
- **Same commit:** any `pyproject.toml` dependency change regenerates every lock
  generated from it.

Each lock's command is recorded in its header (`#    uv pip compile …`), run from
the checkout root with the pinned `uv` (`.venv/bin/uv`, 0.14.0).
`requirements/ci/requirements-ci-hdf5-py3.{14,15}.txt` and
`requirements/ci/requirements-ci-parquet-py3.{14,15}.txt` have no generated header; they are
the `--no-deps` locks for the optional `hdf5` (`h5py`) and `parquet` (`pyarrow`)
extras installed in every planned CI test lane, reproduced exactly by:

```bash
scratch="$(mktemp -d)"
printf 'h5py==3.16.0\n' > "$scratch/hdf5.in"
printf 'pyarrow==27.0.0\n' > "$scratch/parquet.in"
for py in 3.14 3.15; do
  .venv/bin/uv pip compile "$scratch/hdf5.in" --no-deps --generate-hashes \
    --python-version "$py" --no-header --no-annotate \
    -o "requirements/ci/requirements-ci-hdf5-py${py}.txt"
  .venv/bin/uv pip compile "$scratch/parquet.in" --no-deps --generate-hashes \
    --python-version "$py" --no-header --no-annotate \
    -o "requirements/ci/requirements-ci-parquet-py${py}.txt"
done
```

h5py 3.16.0 publishes no CPython 3.15 wheel; the 3.15 lane builds the locked
source distribution with the hash-locked tools of
`requirements/ci/requirements-ci-hdf5-build-py3.15.txt`.

Keep each file's three-line description at the top after regenerating. The
production runtime lock (`docs/trust/sbom/requirements-runtime-py3.14.txt`)
deliberately excludes `h5py` and `pyarrow`, so application code must keep
importing both lazily. The local audit is the CI loop, with the auditor
installed from its lock:

```bash
.venv/bin/python -m pip install --require-hashes -r requirements/ci/requirements-ci-audit-py3.14.txt
git ls-files -z -- '*requirements*.txt' |
  while IFS= read -r -d '' lock; do
    .venv/bin/pip-audit --disable-pip --no-deps --require-hashes -r "$lock"
  done
```

platformdirs 4.14.9 and later refuse a cache directory below a directory that
other users can write. On such a disk, pass `--cache-dir` with a private
directory to each `pip-audit` call.

A dependency whose new major release changes behaviour the project relies on is
held below that major in `pyproject.toml`, with the reason beside the bound, and
the move to the new major becomes its own reviewed change. `sentry-sdk` was held
below 3 until the migration to Sentry 3's explicit zero-PII `data_collection`
profile and allowlisted error envelope (`src/fluctara/telemetry/errors.py`), and
is now bounded to `>=3.0.2,<4`.

### Reproduce the standalone registration check

The offline registration CLI supports Python 3.12. Its marching-cubes
dependency requires NumPy below 2.5 to run with warnings treated as errors.
The server preflight collects the same test files on Python 3.14, where
optional image decoders may be absent. CI repeats them in a separate
environment and rejects any skipped tests. The imaging lock is a test
dependency and stays outside the production SBOM.

Run from the repository root with Python 3.12.16 and Bash. The test
directory boundary keeps the server fixtures out of the standalone run.

```bash
(
  set -euo pipefail
  work=$(mktemp -d)
  trap 'rm -rf -- "$work"' EXIT
  python3.12 -m venv "$work/env"
  source "$work/env/bin/activate"
  python -m pip install --require-hashes --only-binary=:all: \
    -r requirements/ci/requirements-ci-imaging-py3.12.txt
  python -m pip check
  python -m pytest --confcutdir=tests/unit tests/unit/test_sensory_registration.py \
    tests/unit/test_sensory_motion.py -q -rs --timeout=300 2>&1 | tee "$work/registration.log"
  if grep -q 'skipped' "$work/registration.log"; then
    exit 1
  fi
)
```
