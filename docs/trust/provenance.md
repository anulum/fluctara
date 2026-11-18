# Fluctara Build & Release Provenance

## Current state (honest)

- **Nothing is released.** No package exists on PyPI (`fluctara` → 404) or
  crates.io (0 results for `fluctara*`) — verified 2026-07-12. There are no
  GitHub Releases with binary artefacts. Consequently there are no release
  attestations yet — there is nothing to attest.
- The only automated publish pipeline is GitHub Pages (`pages.yml`): the
  static docs site + regenerated OpenAPI schema, deployed via GitHub's OIDC
  (`id-token: write`) — no long-lived deploy credentials.
- Production deploy is a push of published `main` commits from the
  canonical checkout: the files changed since the deployed commit are
  streamed with `git archive` over key-only SSH into the install owned by the
  unprivileged service user, the Rust extension is rebuilt when Rust or its
  lock changed, `DEPLOYED_SHA` is recorded, and the service restarts behind a
  `/health` check. Alembic runs only under the service environment. The
  former pull script `deploy/update.sh` is not used on the current host.

## Supply-chain integrity already in force

| Control | Where |
| --- | --- |
| GitHub Actions SHA-pinned (all 13 `uses:`, tag-resolved + source-verified) | `ci.yml`, `pages.yml` |
| Hash-locked CI dependency installs (`--require-hashes`) | `requirements-ci-py3.{11,12,13}.txt` |
| Committed `Cargo.lock` (exact Rust dependency inventory) | `fluctara-rs/Cargo.lock` |
| Toolchain pins: `maturin==1.12.6`, `mypy==1.20.1`, `bandit==1.9.4`, ruff lockstep | `pyproject.toml`, `.pre-commit-config.yaml` |
| Dependency auditing in CI: `pip-audit`, `cargo audit`, `bandit` medium+ gate | `ci.yml` |
| Fleet Tier-0 rule: any digest/CVE/version pin is verified at source before landing, with a `Verified:` commit trailer | commit discipline + local hook |

## Policy for the first release (activates then, not before)

1. Build artefacts (wheels via maturin, sdist) are produced only in CI from
   a protected tag, never from a developer machine.
2. Each artefact gets GitHub build provenance via
   `actions/attest-build-provenance` (SLSA provenance predicate), and the
   attestation link ships in the release notes.
3. The release SBOMs (Python + per-crate Rust, see [sbom/](sbom/)) are
   regenerated at the release commit and attached to the release.
4. Tags are protected; the release workflow is SHA-pinned like the rest.
5. PyPI publication uses Trusted Publishing (OIDC) — no API tokens at rest.

Until a release exists, the verifiable provenance story is: private repo,
push deploy of published `main` commits, hash-locked dependencies, pinned actions.
