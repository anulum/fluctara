# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CI Workflow Modularity Tests
"""Exercise the distributed ownership inventory and fail-closed workflow audit."""

from __future__ import annotations

import copy
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from zipfile import ZipFile

import pytest
import yaml
from tools import audit_ci_workflow_modularity as modularity
from tools import ci_workflow_inventory as inventory
from tools.ci_workflow_inventory import ArtifactFlow, WorkflowPolicy
from tools.release_evidence import main as collect_evidence
from tools.release_lifecycle import main as record_lifecycle

_ACTION_SHA = "0123456789abcdef0123456789abcdef01234567"


def test_every_committed_dependency_lock_has_a_blocking_audit_with_dated_exceptions() -> None:
    """Pin advisory audits for the actual committed Python and Cargo locks.

    Every Python lock is discovered from Git, including runtime and auxiliary
    locks. The reusable security category already feeds the required gate;
    neither its audit jobs nor their audit steps may be conditional or advisory.
    """
    root = inventory.REPOSITORY_ROOT
    locks = (
        subprocess.check_output(["git", "ls-files", "-z", "--", "*requirements*.txt"], cwd=root)
        .decode()
        .split("\0")[:-1]
    )
    assert locks
    assert not list(root.glob("requirements-ci-*"))
    directory = root / "requirements/ci"
    assert (directory / "requirements-ci-py3.14.txt").is_file()
    for source in directory.glob("requirements-ci-*"):
        if source.suffix == ".txt":
            assert source.relative_to(root).as_posix() in locks
        for line in source.read_text(encoding="utf-8").splitlines():
            if line.startswith(("-c ", "-r ")):
                assert (directory / line.split()[1]).is_file(), source
    assert "docs/trust/sbom/requirements-runtime-py3.14.txt" in locks
    for extra in ("hdf5", "parquet"):
        for python_minor in ("3.14", "3.15"):
            assert f"requirements/ci/requirements-ci-{extra}-py{python_minor}.txt" in locks
    workflow = yaml.load(
        inventory.workflow_path_for_job("security-python").read_text(), Loader=yaml.BaseLoader
    )
    jobs = workflow["jobs"]
    for name in ("security-python", "security-rust"):
        assert "if" not in jobs[name]
        assert "continue-on-error" not in jobs[name]
    audits = [
        step
        for step in jobs["security-python"]["steps"]
        if step.get("name") == "Audit every committed Python dependency lock"
    ]
    assert len(audits) == 1
    assert "if" not in audits[0] and "continue-on-error" not in audits[0]
    # An advisory may be passed over only while osv-scanner.toml accepts it, with a reason and an
    # end date; after that date the OSV scan of the same locks fails.
    accepted = {
        entry["id"]
        for entry in tomllib.loads((root / "osv-scanner.toml").read_text(encoding="utf-8"))[
            "IgnoredVulns"
        ]
        if entry["reason"] and entry["effectiveUntil"]
    }
    # The shell joins a line that ends with a backslash to the next one.
    audit = re.sub(r"\s*\\\n\s*", " ", audits[0]["run"])
    assert set(re.findall(r" --ignore-vuln (\S+)", audit)) <= accepted
    assert re.sub(r" --ignore-vuln \S+", "", audit) == (
        "git ls-files -z -- '*requirements*.txt' |\n"
        "while IFS= read -r -d '' lock; do\n"
        '  pip-audit --disable-pip --no-deps --require-hashes -r "$lock"\n'
        "done\n"
    )
    rust_audits = [
        step for step in jobs["security-rust"]["steps"] if "cargo audit" in step.get("run", "")
    ]
    assert len(rust_audits) == 1
    assert rust_audits[0] == {"run": "cd fluctara-rs && cargo audit"}


def test_code_scanning_and_dependency_review_run_for_public_events_only() -> None:
    """Keep both hosted scans behind the public visibility check."""
    policy = inventory.load_ci_workflow_policy()
    workflow = inventory.workflow_path_for_job("codeql")
    jobs = yaml.load(workflow.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["jobs"]
    coordinator = inventory.REPOSITORY_ROOT / policy["coordinator"]
    callers = yaml.load(coordinator.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["jobs"]
    assert callers["security"]["permissions"] == {"contents": "read", "security-events": "write"}
    for name in ("codeql", "dependency-review"):
        assert name in policy["optional_jobs"]
        assert jobs[name]["if"] == "toJSON(github.event.repository.private) == 'false'"
        assert "continue-on-error" not in jobs[name]
    assert jobs["codeql"]["permissions"] == callers["security"]["permissions"]
    assert jobs["dependency-review"]["permissions"] == {"contents": "read"}
    assert jobs["codeql"]["strategy"]["matrix"]["include"] == [
        {"language": "python", "source-root": "."},
        {"language": "rust", "source-root": "fluctara-rs"},
        {"language": "actions", "source-root": "."},
    ]
    _, review_pr, review_push = jobs["dependency-review"]["steps"]
    assert review_pr["if"] == "github.event_name == 'pull_request'"
    assert review_push["with"]["base-ref"] == "${{ github.event.before }}"
    assert review_push["with"]["head-ref"] == "${{ github.sha }}"


def test_rust_dependency_policy_runs_without_suppressions() -> None:
    """Require the locked default graph and verify that CI pins the scanner."""
    root = inventory.REPOSITORY_ROOT
    workflow = inventory.workflow_path_for_job("rust-dependency-policy")
    job = yaml.load(workflow.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["jobs"][
        "rust-dependency-policy"
    ]
    assert "if" not in job and "continue-on-error" not in job
    installer, scan = job["steps"][-2:]
    assert "0.22.3" in installer["run"]
    assert installer["run"].index("sha256sum --check") < installer["run"].index("tar -xzf")
    assert scan == {
        "name": "Check dependencies for the default Rust feature set",
        "working-directory": "fluctara-rs",
        "run": "cargo deny --locked check",
    }

    policy = tomllib.loads((root / "fluctara-rs/deny.toml").read_text(encoding="utf-8"))
    assert policy["graph"] == {"all-features": False}
    assert policy["advisories"] == {"unmaintained": "all", "unsound": "all", "yanked": "deny"}
    assert policy["bans"] == {
        "multiple-versions": "warn",
        "wildcards": "deny",
        "allow-wildcard-paths": True,
    }
    assert policy["sources"] == {"unknown-registry": "deny", "unknown-git": "deny"}


def test_runtime_image_security_uses_the_built_image_and_a_fresh_db() -> None:
    """Bind the public workflow, SBOM and vulnerability gate to one runner image."""
    path = inventory.workflow_path_for_job("runtime-image")
    workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert workflow["on"] == {
        "push": {"branches": ["main"], "tags": ["v*"]},
        "workflow_dispatch": "",
    }
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["runtime-image"]
    assert job["if"] == "toJSON(github.event.repository.private) == 'false'"
    assert job["runs-on"] == "ubuntu-26.04"
    assert job["env"] == {"IMAGE": "fluctara-runtime:${{ github.sha }}"}
    assert "continue-on-error" not in job

    _, checkout, build, install, sbom, upload, scan = job["steps"]
    assert checkout["with"] == {"persist-credentials": "false"}
    assert 'docker buildx build --load --file Dockerfile --tag "$IMAGE" .' in build["run"]
    assert "docker image inspect" in build["run"]
    assert "0.77.0" in install["run"]
    assert install["run"].index("sha256sum --check --strict") < install["run"].index("tar -xzf")

    assert sbom["run"].index("image --download-db-only") < sbom["run"].index("--skip-db-update")
    assert "--format cyclonedx" in sbom["run"]
    for step in (sbom, scan):
        script = step["run"]
        assert "continue-on-error" not in step and "if" not in step
        assert '--cache-dir "$RUNNER_TEMP/trivy-cache"' in script
        assert "--image-src docker --skip-db-update --scanners vuln" in script
        assert script.rstrip().endswith('"$IMAGE"')

    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"]["name"] == "runtime-image-sbom"
    assert upload["with"]["if-no-files-found"] == "error"
    assert upload["with"]["path"].splitlines() == [
        "${{ runner.temp }}/fluctara-image.cdx.json",
        "${{ runner.temp }}/fluctara-image-id.txt",
    ]
    assert "--ignore-unfixed --severity HIGH,CRITICAL --exit-code 1" in scan["run"]


def _policy() -> WorkflowPolicy:
    """Return a complete one-category policy for isolated mutation tests."""
    return {
        "schema": "fluctara.ci-workflow-inventory.v1",
        "schema_version": 1,
        "coordinator": ".github/workflows/ci.yml",
        "coordinator_triggers": ["push", "pull_request"],
        "required_gate": "required-gate",
        "limits": {
            "coordinator_max_lines": 100,
            "coordinator_max_bytes": 16_384,
            "reusable_max_lines": 100,
            "reusable_max_bytes": 16_384,
            "max_reusable_workflows": 4,
        },
        "categories": [
            {
                "id": "unit-quality",
                "taxonomy_category": 4,
                "workflow": ".github/workflows/ci-unit-quality.yml",
                "caller_needs": [],
                "jobs": ["unit"],
            }
        ],
        "standalone_workflows": [
            {
                "id": "site-deployment",
                "taxonomy_category": 10,
                "workflow": ".github/workflows/pages.yml",
                "triggers": ["push", "workflow_dispatch"],
                "jobs": ["deploy"],
            }
        ],
        "job_order": ["unit"],
        "optional_jobs": [],
        "artifact_flows": [],
    }


def _write_fixture(root: Path, policy: WorkflowPolicy) -> None:
    """Write a valid coordinator, reusable category, standalone and policy."""
    workflow_root = root / ".github/workflows"
    workflow_root.mkdir(parents=True, exist_ok=True)
    (workflow_root / "ci.yml").write_text(
        """name: CI
on:
  push:
  pull_request:
permissions:
  contents: read
jobs:
  unit-quality:
    uses: ./.github/workflows/ci-unit-quality.yml
  required-gate:
    needs: [unit-quality]
    runs-on: ubuntu-latest
    if: always()
    steps:
      - name: Audit runner egress
        if: toJSON(github.event.repository.private) == 'false'
        uses: step-security/harden-runner@2729a7c62761011636927c1fdd6ae297c79cf96c # v2.24.1
        with:
          egress-policy: audit
      - env:
          CATEGORY_RESULTS: ${{ toJSON(needs) }}
        run: |
          failures = {
              name: value["result"]
              for name, value in results.items()
              if value["result"] != "success"
          }
""",
        encoding="utf-8",
    )
    (workflow_root / "ci-unit-quality.yml").write_text(
        f"""name: CI / Unit Quality
on:
  workflow_call:
permissions:
  contents: read
jobs:
  unit:
    runs-on: ubuntu-latest
    steps:
      - name: Audit runner egress
        if: toJSON(github.event.repository.private) == 'false'
        uses: step-security/harden-runner@2729a7c62761011636927c1fdd6ae297c79cf96c # v2.24.1
        with:
          egress-policy: audit
      - uses: actions/checkout@{_ACTION_SHA}
""",
        encoding="utf-8",
    )
    (workflow_root / "pages.yml").write_text(
        f"""name: Pages
on:
  push:
  workflow_dispatch:
permissions:
  contents: read
  pages: write
  id-token: write
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - name: Audit runner egress
        if: toJSON(github.event.repository.private) == 'false'
        uses: step-security/harden-runner@2729a7c62761011636927c1fdd6ae297c79cf96c # v2.24.1
        with:
          egress-policy: audit
      - uses: actions/checkout@{_ACTION_SHA}
""",
        encoding="utf-8",
    )
    (root / "tools").mkdir(exist_ok=True)
    (root / "tests").mkdir(exist_ok=True)
    (root / "scripts").mkdir(exist_ok=True)
    (root / "tools/ci_workflow_policy.json").write_text(json.dumps(policy), encoding="utf-8")


def _activate_fixture(root: Path, policy: WorkflowPolicy, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point both inventory and audit modules at one isolated repository."""
    _write_fixture(root, policy)
    monkeypatch.setattr(inventory, "REPOSITORY_ROOT", root)
    monkeypatch.setattr(inventory, "CI_WORKFLOW_POLICY", root / "tools/ci_workflow_policy.json")
    monkeypatch.setattr(modularity, "REPOSITORY_ROOT", root)


def test_runner_audit_requires_the_public_event_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject missing visibility checks even in standalone workflows."""
    policy = _policy()
    _activate_fixture(tmp_path, policy, monkeypatch)
    pages = tmp_path / ".github/workflows/pages.yml"
    pages.write_text(
        pages.read_text().replace(
            "        if: toJSON(github.event.repository.private) == 'false'\n", ""
        )
    )
    assert any(
        "job deploy must start with public-only runner egress auditing" in error
        for error in modularity.audit_ci_workflow_modularity(policy)
    )


def test_live_inventory_is_complete_unique_bounded_and_green(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Require the real coordinator, reusable categories and standalone workflows to pass."""
    policy = inventory.load_ci_workflow_policy()
    jobs = [job for category in policy["categories"] for job in category["jobs"]]

    assert policy["schema_version"] == 1
    assert len(policy["categories"]) == 9
    assert len(jobs) == len(set(jobs)) == len(policy["job_order"]) == 42
    assert len(policy["standalone_workflows"]) == 11
    assert inventory.workflow_path_for_job("redis").name == "ci-integration-runtime.yml"
    assert inventory.workflow_path_for_job("python-review").name == "dependency-review.yml"
    assert inventory.workflow_path_for_job("rust-review").name == "dependency-review.yml"
    assert inventory.workflow_path_for_job("rust-coverage").name == "rust-validation.yml"
    assert inventory.workflow_path_for_job("runtime-image").name == "image-security.yml"
    assert (
        inventory.workflow_path_for_job("release-source-distributions").name
        == "release-packaging.yml"
    )
    assert inventory.workflow_path_for_job("release-native-wheels").name == "release-packaging.yml"
    flow = policy["artifact_flows"][0]
    assert "studio-export-qualification" in flow["producer_jobs"]
    # Fourteen coverage shards plus the PostgreSQL, compiled-runtime and Studio files.
    assert "product-validation" in flow["producer_categories"] and flow["expected_files"] == 17
    assert modularity.audit_ci_workflow_modularity(policy) == []
    assert modularity.main() == 0
    assert "stable required-gate" in capsys.readouterr().out


def _run_step(job: str, name: str, cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the script of one release step as the hosted runner does."""
    path = inventory.workflow_path_for_job(job)
    steps = yaml.load(path.read_text(), Loader=yaml.BaseLoader)["jobs"][job]["steps"]
    step = next(step for step in steps if step.get("name") == name)
    fixed = {key: value for key, value in step.get("env", {}).items() if "${{" not in value}
    return subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=cwd / step.get("working-directory", "."),
        env={**os.environ, **fixed, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def _compared_release(root: Path) -> None:
    """Pass two equal sets of small builds through the comparison and inventory steps."""
    repository = inventory.REPOSITORY_ROOT
    head = ["git", "rev-parse", "HEAD"]
    commit = subprocess.check_output(head, cwd=repository, text=True)
    app = tomllib.loads((repository / "pyproject.toml").read_text())["project"]["version"]
    cargo = tomllib.loads((repository / "fluctara-rs/Cargo.toml").read_text())
    engine = f"fluctara_python-{cargo['workspace']['package']['version']}"
    builds = {
        "source-distributions": [
            f"fluctara-{app}-py3-none-any.whl",
            f"fluctara-{app}.tar.gz",
            f"{engine}.tar.gz",
        ]
    }
    for machine in ("x86_64", "aarch64"):
        builds[f"native-{machine}"] = [
            f"{engine}-{abi}-manylinux_2_39_{machine}.whl"
            for abi in ("cp314-cp314", "cp314-cp314t", "cp315-cp315")
        ]
    for prefix in ("fluctara", "fluctara-rebuild"):
        for target, names in builds.items():
            build = root / "inputs" / f"{prefix}-{target}"
            (build / "dist").mkdir(parents=True)
            (build / "checks").mkdir()
            (build / "checks/environment.txt").write_text(commit)
            for name in names:
                (build / "dist" / name).write_text(f"content of {name}")
            digests = subprocess.check_output(["sha256sum", "--", *names], cwd=build / "dist")
            (build / "dist/SHA256SUMS").write_bytes(digests)
    subprocess.run(
        ["bash", "tools/compare_release_builds.sh", root / "inputs", root / "release"],
        cwd=repository,
        env={
            **{key: value for key, value in os.environ.items() if not key.startswith("GITHUB_")},
            "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
        },
        check=True,
        capture_output=True,
    )
    shutil.copytree(repository / "docs/trust/sbom", root / "docs/trust/sbom")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "--quiet"], cwd=root, check=True)
    subprocess.run([*git, "commit", "--quiet", "--allow-empty", "-m", "t"], cwd=root, check=True)
    bound = _run_step(
        "compare-release",
        "Bind the source inventories to the compared release",
        root,
        GITHUB_SHA=subprocess.check_output(head, cwd=root, text=True).strip(),
    )
    assert bound.returncode == 0, bound.stderr


@pytest.mark.parametrize("job", ["attest-release", "sign-release"])
def test_each_signer_takes_the_compared_release_and_refuses_any_other(
    tmp_path: Path, job: str
) -> None:
    """The first tagged release failed here: the step counted the files of an older Python set."""
    _compared_release(tmp_path)
    release = tmp_path / "release"
    check = (job, "Check the downloaded release digests", tmp_path)
    accepted = _run_step(*check)
    assert accepted.returncode == 0, accepted.stderr

    wheel = next(release.glob("fluctara_python-*.whl"))
    content = wheel.read_bytes()
    wheel.write_bytes(content + b"changed")
    assert _run_step(*check).returncode != 0
    wheel.unlink()
    assert _run_step(*check).returncode != 0
    wheel.write_bytes(content)
    assert _run_step(*check).returncode == 0
    (release / "added.whl").write_text("not compared")
    assert _run_step(*check).returncode != 0


def test_the_evidence_archive_takes_the_compared_release(tmp_path: Path) -> None:
    """The evidence tool expects the very set of packages that the comparison lets through."""
    _compared_release(tmp_path)
    release = tmp_path / "release"
    project = tomllib.loads((inventory.REPOSITORY_ROOT / "pyproject.toml").read_text())["project"]
    tag = f"v{project['version']}"
    record = tmp_path / "lifecycle.json"
    output = tmp_path / "evidence.zip"
    record_lifecycle(["api", tag, "2026-12-22T18:00:00Z", str(record)])
    command = ["api", tag, str(inventory.REPOSITORY_ROOT), str(release), str(record)]
    collect_evidence([*command, str(output), "--no-public-advisories"])
    with ZipFile(output) as archive:
        for name in ("SHA256SUMS", "SBOM.sha256"):
            assert archive.read(f"release/{name}") == (release / name).read_bytes()

    next(release.glob("*-cp314t-*.whl")).unlink()
    refused = tmp_path / "refused.zip"
    with pytest.raises(ValueError, match="nonempty regular distribution"):
        collect_evidence([*command, str(refused), "--no-public-advisories"])
    assert not refused.exists()


@pytest.mark.parametrize("job", ["attest-release", "sign-release"])
def test_each_signer_requires_the_number_of_one_artifact(tmp_path: Path, job: str) -> None:
    """A skipped or renamed output is empty, and a download without a number takes everything."""
    name = "Require the previous job to identify its output"
    assert _run_step(job, name, tmp_path, ARTIFACT_ID="7654321").returncode == 0
    for value in ("", "0", "-1", "7 8", "7,8", "release"):
        assert _run_step(job, name, tmp_path, ARTIFACT_ID=value).returncode != 0, value


def test_the_provenance_joins_the_release_and_no_file_stays_unsigned(tmp_path: Path) -> None:
    """The release is kept when it has its provenance and each file and list is signed."""
    release = tmp_path / "release"
    release.mkdir()
    for name in ("a.whl", "a.tar.gz", "SBOM.sha256", "SHA256SUMS"):
        (release / name).write_text(name)
        (release / f"{name}.sigstore.json").write_text("{}")
    bundle = tmp_path / "bundle.jsonl"
    bundle.write_text("{}")
    present = (
        "sign-release",
        "Check that the provenance bundle and each signature are present",
        tmp_path,
    )
    assert _run_step(*present).returncode != 0
    collect = ("attest-release", "Collect the provenance bundle", tmp_path)
    collected = _run_step(*collect, BUNDLE=str(bundle))
    assert collected.returncode == 0, collected.stderr
    assert (release / "provenance.jsonl").read_text() == "{}"
    complete = _run_step(*present)
    assert complete.returncode == 0, complete.stderr
    (release / "a.whl.sigstore.json").unlink()
    assert _run_step(*present).returncode != 0
    bundle.write_text("")
    assert _run_step(*collect, BUNDLE=str(bundle)).returncode != 0


def test_only_verified_rebuilds_can_reach_release_signing() -> None:
    """Check both signers, each artifact handoff and the tag trigger in the three workflows."""
    caller_path = inventory.workflow_path_for_job("release-provenance")
    builder_path = inventory.workflow_path_for_job("compare-release")
    signer_path = inventory.workflow_path_for_job("sign-release")
    caller = yaml.load(caller_path.read_text(), Loader=yaml.BaseLoader)
    builder = yaml.load(builder_path.read_text(), Loader=yaml.BaseLoader)
    signatures = yaml.load(signer_path.read_text(), Loader=yaml.BaseLoader)
    assert caller["on"] == {"push": {"tags": ["v*.*.*"]}}
    delegation = caller["jobs"]["release-provenance"]
    assert delegation["uses"] == f"./.github/workflows/{builder_path.name}"
    signing = caller["jobs"]["release-signatures"]
    assert signing["uses"] == f"./.github/workflows/{signer_path.name}"
    assert signing["needs"] == "release-provenance"
    assert signing["with"] == {"artifact-id": "${{ needs.release-provenance.outputs.artifact-id }}"}
    for workflow in (caller, builder, signatures):
        assert workflow["permissions"] == {"contents": "read"}
    assert builder["on"]["workflow_call"]["outputs"]["artifact-id"]["value"] == (
        "${{ jobs.attest-release.outputs.artifact-id }}"
    )
    assert signatures["on"]["workflow_call"]["inputs"]["artifact-id"]["required"] == "true"
    jobs = builder["jobs"]
    compare = jobs["compare-release"]
    assert compare["needs"] == ["release-source-distributions", "release-native-wheels"]
    for name in compare["needs"]:
        matrix = jobs[name]["strategy"]["matrix"]
        assert matrix["prefix"] == ["fluctara", "fluctara-rebuild"]
        assert "permissions" not in jobs[name]
    assert jobs["release-native-wheels"]["strategy"]["matrix"]["architecture"] == [
        "x86_64",
        "aarch64",
    ]
    assert "permissions" not in compare
    assert compare["steps"][-3]["run"] == "bash tools/compare_release_builds.sh inputs release"
    binding = compare["steps"][-2]["run"]
    assert 'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"' in binding
    assert "docs/trust/sbom/*.cdx.json docs/trust/sbom/rust/*.cdx.json" in binding
    assert "sha256sum -- SBOM.sha256 >> SHA256SUMS" in binding
    assert compare["steps"][-1]["id"] == "verified"
    assert compare["outputs"]["artifact-id"] == "${{ steps.verified.outputs.artifact-id }}"
    attester = jobs["attest-release"]
    signer = signatures["jobs"]["sign-release"]
    assert attester["needs"] == "compare-release"
    assert attester["steps"][-1]["id"] == "attested"
    assert attester["outputs"]["artifact-id"] == "${{ steps.attested.outputs.artifact-id }}"
    for job in (attester, signer, delegation, signing):
        assert job["if"].strip() == (
            "github.event_name == 'push' && github.ref_type == 'tag' && "
            "github.repository == 'anulum/fluctara' && "
            "github.event.repository.visibility == 'public'"
        )
    token = {"contents": "read", "id-token": "write"}
    assert signing["permissions"] == signer["permissions"] == token
    assert (
        delegation["permissions"] == attester["permissions"] == {**token, "attestations": "write"}
    )
    source = {
        "actions/attest": (attester, "${{ needs.compare-release.outputs.artifact-id }}"),
        "sigstore/gh-action-sigstore-python": (signer, "${{ inputs.artifact-id }}"),
    }
    given: dict[str, dict[str, str]] = {}
    for action, (job, artifact) in source.items():
        actions = {
            step["uses"].split("@")[0]: step["with"] for step in job["steps"] if "uses" in step
        }
        assert list(actions) == [
            "step-security/harden-runner",
            "actions/download-artifact",
            action,
            "actions/upload-artifact",
        ]
        assert actions["actions/download-artifact"]["artifact-ids"] == artifact
        given[action] = actions[action]
    sigstore = given["sigstore/gh-action-sigstore-python"]
    assert sigstore["release-signing-artifacts"] == "false"
    assert sigstore["verify"] == "true"
    assert sigstore["verify-cert-identity"] == (
        "https://github.com/anulum/fluctara/.github/workflows/"
        "release-signatures.yml@${{ github.ref }}"
    )
    assert sigstore["verify-oidc-issuer"] == "https://token.actions.githubusercontent.com"
    assert (
        sigstore["inputs"].split()
        == given["actions/attest"]["subject-path"].split()
        == [
            "release/*.whl",
            "release/*.tar.gz",
            "release/SBOM.sha256",
            "release/SHA256SUMS",
        ]
    )


def test_inventory_reconstructs_jobs_and_resolves_every_owner() -> None:
    """Expose distributed jobs through one ordered compatibility view."""
    policy = inventory.load_ci_workflow_policy()
    source = inventory.read_ci_workflow_source()
    paths = inventory.governed_workflow_paths(policy)

    assert source.count("  native-docs:\n") == 1
    assert source.count("  required-gate:\n") == 1
    assert source.count("  sphinx:\n") == 1
    assert source.count("  studio-export-qualification:\n") == 1
    assert (
        inventory.workflow_path_for_job("studio-export-qualification").name
        == "ci-product-validation.yml"
    )
    assert "studio-export-qualification" not in policy["optional_jobs"]
    assert inventory.workflow_path_for_job("sphinx").name == "ci-documentation.yml"
    assert source.index("  native-docs:\n") < source.index("  python:\n")
    assert inventory.workflow_path_for_job("mypy").name == "ci-static-analysis.yml"
    assert source.count("  browser-fixture-lifetime:\n") == 1
    assert (
        inventory.workflow_path_for_job("browser-fixture-lifetime").name
        == "ci-integration-runtime.yml"
    )
    assert inventory.workflow_path_for_job("python-compatibility").name == "ci-unit-quality.yml"
    assert (
        inventory.workflow_path_for_job("python-dependency-canary").name == "dependency-canary.yml"
    )
    assert (
        inventory.workflow_path_for_job("compiled-decoder-properties").name
        == "defensive-testing.yml"
    )
    assert inventory.workflow_path_for_job("mutation-ratchet").name == "defensive-testing.yml"
    assert inventory.workflow_path_for_job("scorecard").name == "scorecard.yml"
    assert inventory.workflow_path_for_job("deploy").name == "pages.yml"
    assert inventory.workflow_path_for_job("required-gate").name == "ci.yml"
    assert paths[0].name == "ci.yml"
    assert [path.name for path in paths[-11:]] == [
        "image-security.yml",
        "dependency-canary.yml",
        "dependency-review.yml",
        "defensive-testing.yml",
        "rust-validation.yml",
        "release-packaging.yml",
        "release-provenance.yml",
        "release-signatures.yml",
        "scorecard.yml",
        "pages.yml",
        "manual.yml",
    ]
    assert len(inventory.reusable_workflow_paths()) == 9
    with pytest.raises(KeyError):
        inventory.workflow_path_for_job("unknown-job")


def test_inventory_refuses_non_object_duplicate_missing_gate_and_missing_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail closed when the policy or compatibility view is incomplete."""
    policy = _policy()
    _activate_fixture(tmp_path, policy, monkeypatch)
    policy_path = tmp_path / "tools/ci_workflow_policy.json"

    policy_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        inventory.load_ci_workflow_policy()
    policy_path.write_text(json.dumps(policy), encoding="utf-8")

    category = tmp_path / ".github/workflows/ci-unit-quality.yml"
    category.write_text(category.read_text() + "  unit:\n    runs-on: ubuntu-latest\n")
    with pytest.raises(ValueError, match="multiple times"):
        inventory.read_ci_workflow_source()

    _write_fixture(tmp_path, policy)
    coordinator = tmp_path / ".github/workflows/ci.yml"
    coordinator.write_text("name: CI\non:\n  push:\njobs:\n", encoding="utf-8")
    with pytest.raises(ValueError, match="required gate"):
        inventory.read_ci_workflow_source()

    coordinator.write_text("name: CI\non:\n  push:\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing jobs"):
        inventory.read_ci_workflow_source()

    _write_fixture(tmp_path, policy)
    altered = copy.deepcopy(policy)
    altered["job_order"] = ["unit", "absent"]
    policy_path.write_text(json.dumps(altered), encoding="utf-8")
    with pytest.raises(ValueError, match="missing jobs"):
        inventory.read_ci_workflow_source()


def test_inventory_refuses_one_job_in_multiple_reusables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The compatibility reader must not hide duplicate physical ownership."""
    policy = _policy()
    duplicate = copy.deepcopy(policy["categories"][0])
    duplicate["id"] = "duplicate"
    duplicate["workflow"] = ".github/workflows/ci-duplicate.yml"
    policy["categories"].append(duplicate)
    _activate_fixture(tmp_path, policy, monkeypatch)
    original = tmp_path / ".github/workflows/ci-unit-quality.yml"
    (tmp_path / ".github/workflows/ci-duplicate.yml").write_text(original.read_text())

    with pytest.raises(ValueError, match="multiple reusable workflows"):
        inventory.read_ci_workflow_source()


def test_audit_reports_policy_coordinator_and_physical_inventory_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject unsupported policy, oversize coordinator and undeclared files."""
    policy = _policy()
    _activate_fixture(tmp_path, policy, monkeypatch)
    policy["schema"] = "wrong"
    policy["schema_version"] = 2
    policy["limits"]["max_reusable_workflows"] = 0
    policy["limits"]["coordinator_max_lines"] = 1
    policy["limits"]["coordinator_max_bytes"] = 1
    policy["categories"].append(copy.deepcopy(policy["categories"][0]))
    policy["categories"][0]["taxonomy_category"] = 99
    (tmp_path / ".github/workflows/undeclared.yml").write_text("name: stray\n")
    coordinator = tmp_path / ".github/workflows/ci.yml"
    coordinator.write_text(coordinator.read_text().replace("name: CI", "name: CI\nenv: {}"))
    coordinator.write_text(coordinator.read_text().replace("contents: read", "contents: write", 1))
    coordinator.write_text(coordinator.read_text().replace("  pull_request:\n", ""))

    errors = modularity.audit_ci_workflow_modularity(policy)

    assert any("schema is unsupported" in error for error in errors)
    assert any("schema_version" in error for error in errors)
    assert any("count exceeds" in error for error in errors)
    assert any("identifiers must be unique" in error for error in errors)
    assert any("taxonomy" in error for error in errors)
    assert any("physical workflows" in error for error in errors)
    assert any("line limit" in error for error in errors)
    assert any("byte limit" in error for error in errors)
    assert any("allowed surface" in error for error in errors)
    assert any("read-only" in error for error in errors)
    assert any("triggers differ" in error for error in errors)


def test_audit_reports_reusable_ownership_dependencies_sizes_and_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject direct triggers, wrong jobs, cross-needs and mutable dependencies."""
    policy = _policy()
    _activate_fixture(tmp_path, policy, monkeypatch)
    policy["limits"]["reusable_max_lines"] = 1
    policy["limits"]["reusable_max_bytes"] = 1
    policy["categories"][0]["jobs"] = ["expected"]
    policy["categories"][0]["caller_needs"] = ["foreign"]
    policy["optional_jobs"] = ["unit", "absent"]
    category = tmp_path / ".github/workflows/ci-unit-quality.yml"
    category.write_text(
        category.read_text()
        .replace("workflow_call:", "push:")
        .replace("contents: read", "contents: write")
        .replace("  unit:\n", "  unit:\n    needs: foreign\n")
        .replace(f"actions/checkout@{_ACTION_SHA}", "actions/checkout@main")
    )
    coordinator = tmp_path / ".github/workflows/ci.yml"
    coordinator.write_text(
        coordinator.read_text()
        .replace("uses: ./.github/workflows/ci-unit-quality.yml", "runs-on: ubuntu-latest")
        .replace("needs: [unit-quality]", "needs: []")
    )

    errors = modularity.audit_ci_workflow_modularity(policy)

    assert any("reusable workflow line limit" in error for error in errors)
    assert any("reusable workflow byte limit" in error for error in errors)
    assert any("expose only workflow_call" in error for error in errors)
    assert any("reusable workflow must retain" in error for error in errors)
    assert any("job order or ownership" in error for error in errors)
    assert any("cross-category needs" in error for error in errors)
    assert any("optional job" in error for error in errors)
    assert any("contains executable steps" in error for error in errors)
    assert any("targets the wrong revision" in error for error in errors)
    assert any("incorrect dependencies" in error for error in errors)
    assert any("unpinned action" in error for error in errors)
    assert any("incomplete or duplicated" in error for error in errors)
    assert any("undeclared job" in error for error in errors)


def test_audit_reports_gate_standalone_and_reader_bypasses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject a weak aggregate gate, standalone drift and direct coordinator reader."""
    policy = _policy()
    _activate_fixture(tmp_path, policy, monkeypatch)
    coordinator = tmp_path / ".github/workflows/ci.yml"
    coordinator.write_text(
        coordinator.read_text()
        .replace("needs: [unit-quality]", "needs: []")
        .replace("if: always()", "if: success()")
        .replace("toJSON(needs)", "needs")
        .replace('value["result"] != "success"', "False")
    )
    pages = tmp_path / ".github/workflows/pages.yml"
    pages.write_text(pages.read_text().replace("  workflow_dispatch:\n", ""))
    (tmp_path / "scripts/bad_reader.py").write_text(
        'Path(".github/workflows/ci.yml").read_text()\n', encoding="utf-8"
    )

    errors = modularity.audit_ci_workflow_modularity(policy)

    assert any("does not aggregate" in error for error in errors)
    assert any("if: always" in error for error in errors)
    assert any("does not fail closed" in error for error in errors)
    assert any("standalone triggers" in error for error in errors)
    assert any("distributed workflow inventory" in error for error in errors)


def test_audit_reports_action_and_service_pin_failures_directly(tmp_path: Path) -> None:
    """Exercise immutable dependency checks including local-action boundaries."""
    workflow = {
        "jobs": {
            "job": {
                "uses": "./wrong/action",
                "steps": [{"uses": "owner/action@main"}],
                "services": {"db": {"image": "postgres:16"}},
            },
            "ignored": "not-a-job",
        }
    }
    errors: list[str] = []

    modularity._check_action_pins(workflow, tmp_path / "ci.yml", errors)

    assert any("invalid local action" in error for error in errors)
    assert any("unpinned action" in error for error in errors)
    assert any("unpinned image" in error for error in errors)
    malformed: list[str] = []
    modularity._check_action_pins({"jobs": []}, tmp_path / "bad.yml", malformed)
    assert any("jobs must be a mapping" in error for error in malformed)

    quiet: list[str] = []
    modularity._check_action_pins(
        {"jobs": {"job": {"steps": "not-a-list", "services": "not-a-mapping"}}},
        tmp_path / "quiet.yml",
        quiet,
    )
    assert quiet == []


def test_private_helpers_refuse_missing_jobs_and_ignore_missing_reader_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover helper refusal and a repository without optional reader roots."""
    workflow = tmp_path / "workflow.yml"
    workflow.write_text("name: empty\njobs: {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="workflow job not found"):
        modularity._job_text(workflow, "absent")

    monkeypatch.setattr(modularity, "REPOSITORY_ROOT", tmp_path / "missing")
    errors: list[str] = []
    modularity._check_no_direct_coordinator_readers(errors)
    assert errors == []


def test_artifact_flow_guard_reports_every_broken_edge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject unknown consumers, wrong owners, ordering and missing artefacts."""
    policy = _policy()
    producer = copy.deepcopy(policy["categories"][0])
    producer["id"] = "producer"
    producer["jobs"] = ["producer-job"]
    consumer = copy.deepcopy(policy["categories"][0])
    consumer["id"] = "consumer"
    consumer["jobs"] = ["different-consumer-job"]
    consumer["caller_needs"] = []
    policy["categories"] = [producer, consumer]
    broken_flow: ArtifactFlow = {
        "id": "broken",
        "consumer_category": "consumer",
        "consumer_job": "consumer-job",
        "producer_categories": ["producer"],
        "producer_jobs": ["missing-producer-job"],
        "artifact_pattern": "evidence-*",
        "expected_files": 2,
    }
    policy["artifact_flows"] = [broken_flow]
    monkeypatch.setattr(modularity, "workflow_path_for_job", lambda _job: tmp_path / "x.yml")
    monkeypatch.setattr(modularity, "_job_text", lambda _path, _job: "no artefact contract")
    errors: list[str] = []

    modularity._check_artifact_flows(policy, errors)

    assert any("consumer ownership" in error for error in errors)
    assert any("caller dependencies" in error for error in errors)
    assert any("producer ownership" in error for error in errors)
    assert any("does not upload" in error for error in errors)
    assert any("consumer contract" in error for error in errors)

    policy["artifact_flows"][0]["consumer_category"] = "absent"
    unknown: list[str] = []
    modularity._check_artifact_flows(policy, unknown)
    assert any("unknown consumer" in error for error in unknown)


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("coordinator-jobs", "coordinator jobs must be a mapping"),
        ("category-jobs", "jobs must be a mapping"),
        ("category-job", "job unit must be a mapping"),
        ("caller", "missing reusable call"),
        ("standalone-jobs", "standalone job ownership"),
        ("duplicate-standalone", "duplicated across workflow owners"),
        ("missing-gate", "missing required gate"),
    ],
)
def test_audit_refuses_malformed_job_surfaces(
    mutation: str,
    expected: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every coordinator, category, standalone and gate mapping fails closed."""
    policy = _policy()
    _activate_fixture(tmp_path, policy, monkeypatch)
    coordinator = tmp_path / ".github/workflows/ci.yml"
    category = tmp_path / ".github/workflows/ci-unit-quality.yml"
    pages = tmp_path / ".github/workflows/pages.yml"
    if mutation == "coordinator-jobs":
        coordinator.write_text(
            "name: CI\non:\n  push:\n  pull_request:\npermissions:\n  contents: read\njobs: []\n",
            encoding="utf-8",
        )
    elif mutation == "category-jobs":
        category.write_text(
            "name: CI / Unit Quality\non:\n  workflow_call:\n"
            "permissions:\n  contents: read\njobs: []\n",
            encoding="utf-8",
        )
    elif mutation == "category-job":
        category.write_text(category.read_text().split("jobs:\n", 1)[0] + "jobs:\n  unit: scalar\n")
    elif mutation == "caller":
        coordinator.write_text(
            coordinator.read_text().replace(
                "  unit-quality:\n    uses: ./.github/workflows/ci-unit-quality.yml\n",
                "  unit-quality: scalar\n",
            )
        )
    elif mutation == "standalone-jobs":
        pages.write_text(
            "name: Pages\non:\n  push:\n  workflow_dispatch:\n"
            "permissions:\n  contents: read\n  pages: write\n  id-token: write\njobs: []\n",
            encoding="utf-8",
        )
    elif mutation == "duplicate-standalone":
        policy["standalone_workflows"][0]["jobs"] = ["unit"]
        pages.write_text(pages.read_text().replace("  deploy:\n", "  unit:\n"))
    else:
        assert mutation == "missing-gate"
        policy["required_gate"] = "absent-gate"

    errors = modularity.audit_ci_workflow_modularity(policy)

    assert any(expected in error for error in errors)


def test_audit_refuses_non_mapping_workflow_and_invalid_needs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Syntactically valid YAML must still have valid workflow and graph shapes."""
    policy = _policy()
    _activate_fixture(tmp_path, policy, monkeypatch)
    category = tmp_path / ".github/workflows/ci-unit-quality.yml"
    category.write_text("[]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="workflow must be a mapping"):
        modularity.audit_ci_workflow_modularity(policy)
    with pytest.raises(ValueError, match="job needs"):
        modularity._needs({"needs": {"bad": "shape"}})
    assert modularity._needs({"needs": "one"}) == ["one"]


def test_main_returns_failure_and_prints_each_violation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command-line gate must surface every deterministic violation."""
    monkeypatch.setattr(modularity, "audit_ci_workflow_modularity", lambda: ["first", "second"])

    assert modularity.main() == 1
    assert capsys.readouterr().out.splitlines() == ["first", "second"]


def test_script_entrypoint_executes_the_live_gate() -> None:
    """The directly executable audit path must return through ``SystemExit``."""
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(modularity.__file__), run_name="__main__")
    assert raised.value.code == 0
