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
| `fluctara-python-runtime.cdx.json` | Python runtime dependency set — what production installs (`pip install -e ".[all]"`), resolved for CPython 3.12/linux | CycloneDX 1.6 | `requirements-runtime-py3.12.txt` (committed alongside, hash-pinned) |
| `rust/<crate>.cdx.json` (16 files) | Per-crate dependency graph of the Rust workspace, path-neutral and reproducible | CycloneDX 1.3 (cargo-cyclonedx 0.5.9) | `fluctara-rs/Cargo.lock` (committed) |

CI-environment inventories (runtime + dev/test toolchain) are the
hash-locked `requirements-ci-py3.{11,12,13}.txt` files at the repository
root — those ARE the exact CI installs (`--require-hashes`), so they double
as the CI SBOMs' source of truth.

## Regeneration

```bash
# Install the pinned generators inside this project's virtual environment:
.venv/bin/python -m pip install "uv==0.12.23" "cyclonedx-bom==7.5.0"

# Generate both Python artefacts, then validate their full parity:
.venv/bin/python tools/runtime_sbom.py generate

# Check committed artefacts without network access or regeneration:
.venv/bin/python tools/runtime_sbom.py check

# Rust per-crate SBOMs with the pinned cargo-cyclonedx 0.5.9 on PATH
# (cargo install cargo-cyclonedx --version 0.5.9 --locked):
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
`fluctara-rs/Cargo.lock`, or a missing workspace member.

The Python generator pins its own tool versions, resolves for CPython 3.12,
hash-pins every distribution, and requests reproducible CycloneDX 1.6 output.
It validates direct-dependency coverage, package/version/hash parity, component
references, generator versions, and reproducibility metadata before replacing
either committed artefact. `tests/unit/test_runtime_sbom.py` is the automatic
drift gate.

Regenerate on: any runtime dependency change and any `fluctara-rs/Cargo.lock` change (same commit), and at every release.
