# Fluctara Build & Release Provenance

## Current state (honest)

- **The releases from 0.5.0 on carry their packages.** Every version since
  0.2.0 has a [GitHub release](https://github.com/anulum/fluctara/releases), and
  Zenodo archives them since 0.3.2 ([DOI](https://doi.org/10.5281/zenodo.24985458)).
  The releases 0.5.0, 0.5.1 and 0.5.2 each hold the application wheel, the
  native wheels, both source distributions, their signatures, the build
  provenance, both digest lists and a lifecycle declaration. The declaration has
  no signature of its own. Earlier releases carry source only, and `fluctara` is
  on neither PyPI nor crates.io (checked 2026-12-31).
- **Built packages are signed in CI.** On a version tag,
  `release-provenance.yml` builds the source distributions and the native
  wheels twice, compares both builds byte for byte, attests the origin of each
  file and signs it with Sigstore. It passed for v0.4.1, v0.4.2 and every
  version from v0.5.0 to v0.5.2. The signed files stay with the workflow run for 14 days. Attaching them to the
  release is a separate step by hand. The
  [verification commands](../../CONTRIBUTING.md#verify-release-packages)
  work on the files from either place.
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
  `DEPLOYED_SHA`, and restarts the service behind a `/ready` check. The tree of
  the release before it stays on the host for `deploy/rollback.sh`. The host
  keeps no Git checkout and no repository credentials.

## Supply-chain integrity already in force

| Control | Where |
| --- | --- |
| Every GitHub Action pinned to a full commit, held by a CI check | `.github/workflows/`, `tools/audit_ci_workflow_modularity.py` |
| Hash-locked CI dependency installs (`--require-hashes`) | `requirements/ci/requirements-ci-py3.{14,15}.txt` |
| Committed `Cargo.lock` (exact Rust dependency inventory) | `fluctara-rs/Cargo.lock` |
| Exact versions of the build and analysis tools, among them maturin, mypy, bandit and ruff | `pyproject.toml`, `.pre-commit-config.yaml` |
| Dependency auditing in CI: `pip-audit`, `cargo audit`, `bandit` medium+ gate | `ci.yml` |
| Secret scan on every push: gitleaks v8.30.1 (pinned revision, Go checksum database) over the whole history, a planted-secret negative control; staged changes scanned by the tracked pre-commit hook | `ci-security.yml`, `.gitleaks.toml`, `.pre-commit-config.yaml` |
| Release-pinned linters verified at their published digest: hadolint 2.20.0 (all tracked Dockerfiles, including the development container) and typos 1.54.1 (spelling, with the same release frozen in the pre-commit hook) | `ci-static-analysis.yml`, `.pre-commit-config.yaml`, `.typos.toml` |
| Every digest, advisory and version pin is checked at its source before it lands | commit messages |

## Policy for published packages

1. Packages are built only in CI from a version tag, never on a developer
   machine.
2. Each file gets a Sigstore signature and a GitHub build attestation. The
   verification commands named above check both.
3. The inventories of the Python and Rust components (see [sbom/](sbom/))
   belong to the release commit, and their digests are signed with it.
4. Every action of the release workflow is pinned to a commit.
5. A package index would receive the files through Trusted Publishing, with
   no API token at rest. PyPI publication will not start before version 1.0.

The [release evidence page](release-evidence.md) describes the support
record and the security documents that accompany a release.
