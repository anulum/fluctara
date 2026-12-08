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
import runpy
import subprocess
from pathlib import Path

import pytest
import yaml
from tools import audit_ci_workflow_modularity as modularity
from tools import ci_workflow_inventory as inventory
from tools.ci_workflow_inventory import ArtifactFlow, WorkflowPolicy

_ACTION_SHA = "0123456789abcdef0123456789abcdef01234567"


def test_every_committed_dependency_lock_has_an_unfiltered_blocking_audit() -> None:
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
    assert "docs/trust/sbom/requirements-runtime-py3.12.txt" in locks
    for extra in ("hdf5", "parquet"):
        for python_minor in ("3.11", "3.12", "3.13"):
            assert f"requirements-ci-{extra}-py{python_minor}.txt" in locks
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
    assert audits[0]["run"] == (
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


def test_live_inventory_is_complete_unique_bounded_and_green(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Require the real coordinator, reusable categories and Pages owner to pass."""
    policy = inventory.load_ci_workflow_policy()
    jobs = [job for category in policy["categories"] for job in category["jobs"]]

    assert policy["schema_version"] == 1
    assert len(policy["categories"]) == 9
    assert len(jobs) == len(set(jobs)) == len(policy["job_order"]) == 31
    assert len(policy["standalone_workflows"]) == 1
    flow = policy["artifact_flows"][0]
    assert "studio-export-qualification" in flow["producer_jobs"]
    # Fourteen coverage shards plus the PostgreSQL, compiled-runtime and Studio files.
    assert "product-validation" in flow["producer_categories"] and flow["expected_files"] == 17
    assert modularity.audit_ci_workflow_modularity(policy) == []
    assert modularity.main() == 0
    assert "stable required-gate" in capsys.readouterr().out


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
    assert inventory.workflow_path_for_job("deploy").name == "pages.yml"
    assert inventory.workflow_path_for_job("required-gate").name == "ci.yml"
    assert paths[0].name == "ci.yml"
    assert paths[-1].name == "pages.yml"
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
        category.write_text(
            category.read_text().replace(
                "  unit:\n    runs-on: ubuntu-latest\n    steps:\n"
                f"      - uses: actions/checkout@{_ACTION_SHA}\n",
                "  unit: scalar\n",
            )
        )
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
    elif mutation == "missing-gate":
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
