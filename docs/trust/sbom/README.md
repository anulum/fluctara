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
# Python runtime lock (input) — from pyproject, prod extra set:
uv pip compile pyproject.toml --extra all --generate-hashes \
  --python-version 3.12 \
  --output-file docs/trust/sbom/requirements-runtime-py3.12.txt

# Python SBOM from that lock:
uvx --from cyclonedx-bom cyclonedx-py requirements \
  docs/trust/sbom/requirements-runtime-py3.12.txt \
  -o docs/trust/sbom/fluctara-python-runtime.cdx.json

# Rust per-crate SBOMs (writes <crate>.cdx.json next to each Cargo.toml):
cd fluctara-rs && cargo cyclonedx -f json
mv crates/*/*.cdx.json ../docs/trust/sbom/rust/
```

Regenerate on: any dependency change (same commit), and at every release.
