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
| `rust/<crate>.cdx.json` (16 files) | Per-crate dependency graph of the Rust workspace | CycloneDX 1.3 (cargo-cyclonedx 0.5.9) | `fluctara-rs/Cargo.lock` (committed) |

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

# Rust per-crate SBOMs (writes <crate>.cdx.json next to each Cargo.toml):
cd fluctara-rs && cargo cyclonedx -f json
mv crates/*/*.cdx.json ../docs/trust/sbom/rust/
```

The Python generator pins its own tool versions, resolves for CPython 3.12,
hash-pins every distribution, and requests reproducible CycloneDX 1.6 output.
It validates direct-dependency coverage, package/version/hash parity, component
references, generator versions, and reproducibility metadata before replacing
either committed artefact. `tests/unit/test_runtime_sbom.py` is the automatic
drift gate.

Regenerate on: any runtime dependency change (same commit), and at every release.
