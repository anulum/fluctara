# Fluctara Build & Release Provenance

## Current state (honest)

- **Nothing is released.** No package exists on PyPI (`fluctara` → 404) or
  crates.io (0 results for `fluctara*`) — verified 2026-07-12. There are no
  GitHub Releases with binary artefacts. Consequently there are no release
  attestations yet — there is nothing to attest.
- The public website is published automatically (`pages.yml`). A build job
  without write access validates and assembles it. A second job commits the
  result to the `gh-pages` branch, which GitHub Pages serves. It uses the
  short-lived token of the run; there are no long-lived deploy credentials.
- Production deploy is a push of a published `main` commit from the
  canonical checkout with `deploy/release.sh`: the commit must be the tip of
  `origin/main`; its exact tree is streamed with `git archive` over key-only
  SSH into a staging directory and proved byte for byte against a SHA-256
  manifest made locally from the same Git object; then that commit's own
  staged `deploy/update.sh` runs as a transient host unit (independent of the
  client session) and backs up all eight databases, syncs the tree into the
  install owned by the unprivileged service user (runtime-only paths kept),
  rebuilds the Rust extension when Rust sources changed, rehearses and runs
  Alembic only when migrations changed, dry-imports the app, records
  `DEPLOYED_SHA`, and restarts the service behind a `/ready` check. The host
  keeps no Git checkout and no repository credentials.

## Supply-chain integrity already in force

| Control | Where |
| --- | --- |
| GitHub Actions SHA-pinned (all 13 `uses:`, tag-resolved + source-verified) | `ci.yml`, `pages.yml` |
| Hash-locked CI dependency installs (`--require-hashes`) | `requirements/ci/requirements-ci-py3.{14,15}.txt` |
| Committed `Cargo.lock` (exact Rust dependency inventory) | `fluctara-rs/Cargo.lock` |
| Toolchain pins: `maturin==1.12.6`, `mypy==1.20.1`, `bandit==1.9.4`, ruff lockstep | `pyproject.toml`, `.pre-commit-config.yaml` |
| Dependency auditing in CI: `pip-audit`, `cargo audit`, `bandit` medium+ gate | `ci.yml` |
| Secret scan on every push: gitleaks v8.30.1 (pinned revision, Go checksum database) over the whole history, a planted-secret negative control; staged changes scanned by the tracked pre-commit hook | `ci-security.yml`, `.gitleaks.toml`, `.pre-commit-config.yaml` |
| Release-pinned linters verified at their published digest: hadolint 2.16.1 (all tracked Dockerfiles, including the development container) and typos 1.53.0 (spelling, with the same release frozen in the pre-commit hook) | `ci-static-analysis.yml`, `.pre-commit-config.yaml`, `.typos.toml` |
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
