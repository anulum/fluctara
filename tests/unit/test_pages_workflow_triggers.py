# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The site workflow runs whenever the code it validates with changes
"""``.github/workflows/pages.yml`` must trigger on every tool its jobs run.

The site deploys only after its validators pass. A change to a module those
validators import changes what "valid" means, so it must run the workflow too.
These tests derive the set from the workflow itself: the tools its steps run,
and every ``tools`` module they import, directly or not.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "pages.yml"


def _workflow() -> dict[Any, Any]:
    """Return the parsed workflow."""
    loaded = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _trigger_paths(workflow: dict[Any, Any]) -> set[str]:
    """Return the push path filters (PyYAML reads the ``on`` key as ``True``)."""
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict)
    return set(triggers["push"]["paths"])


def _run_tools(workflow: dict[Any, Any]) -> set[Path]:
    """Return the ``tools`` files the steps of every job of the workflow run."""
    run = "\n".join(
        step.get("run", "") for job in workflow["jobs"].values() for step in job["steps"]
    )
    files = {Path(path) for path in re.findall(r"python\s+(tools/[\w/]+\.py)", run)}
    files |= {
        Path(*module.split(".")).with_suffix(".py")
        for module in re.findall(r"python\s+-m\s+(tools\.[\w.]+)", run)
    }
    return files


def _module_file(module: str) -> Path | None:
    """Return the repository file of a ``tools`` module, or ``None`` outside the tree."""
    plain = Path(*module.split(".")).with_suffix(".py")
    package = Path(*module.split(".")) / "__init__.py"
    for candidate in (plain, package):
        if (ROOT / candidate).is_file():
            return candidate
    return None


def _tools_imports(path: Path) -> set[Path]:
    """Return the ``tools`` files one module imports."""
    found: set[Path] = set()
    for node in ast.walk(ast.parse((ROOT / path).read_text(encoding="utf-8"))):
        modules: list[str] = []
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.split(".")[0] == "tools"
        ):
            modules = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
        elif isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names if alias.name.split(".")[0] == "tools"]
        found |= {file for file in map(_module_file, modules) if file is not None}
    return found


def _closure(start: set[Path]) -> set[Path]:
    """Return ``start`` and every ``tools`` file it imports, transitively."""
    seen: set[Path] = set()
    pending = list(start)
    while pending:
        path = pending.pop()
        if path not in seen:
            seen.add(path)
            pending.extend(_tools_imports(path))
    return seen


def test_the_workflow_runs_the_site_validators() -> None:
    """The derivation sees the validators, so an empty set cannot pass silently."""
    run = _run_tools(_workflow())
    assert Path("tools/public_site_gate.py") in run
    assert Path("tools/public_search_operations.py") in run
    assert len(run) >= 6


def test_every_module_the_validators_load_triggers_the_workflow() -> None:
    """A change to any tools module the workflow's jobs load runs the site workflow."""
    workflow = _workflow()
    paths = _trigger_paths(workflow)
    missing = sorted(str(path) for path in _closure(_run_tools(workflow)) if str(path) not in paths)
    assert missing == []


def test_the_closure_follows_imports_beyond_the_first_level() -> None:
    """The validators' imports reach modules none of them names directly."""
    run = _run_tools(_workflow())
    direct = set().union(*(_tools_imports(path) for path in run))
    assert _closure(run) - run - direct


def test_the_deploy_job_publishes_only_the_finished_build() -> None:
    """Only the deploy job may write; it publishes the branch and then requests its build."""
    workflow = _workflow()
    jobs = workflow["jobs"]
    assert workflow["permissions"] == {"contents": "read"}
    assert "permissions" not in jobs["site-build"]
    assert jobs["deploy"]["permissions"] == {"contents": "write", "pages": "write"}
    assert jobs["deploy"]["needs"] == "site-build"
    assert [step.get("uses", "").split("@")[0] for step in jobs["deploy"]["steps"]] == [
        "step-security/harden-runner",
        "actions/checkout",
        "actions/download-artifact",
        "",
        "",
    ]
    script = "tools/publish_site_branch.sh"
    publish, request = jobs["deploy"]["steps"][-2:]
    assert publish["run"] == f'bash {script} "$RUNNER_TEMP/fluctara-pages"'
    assert request["run"] == 'gh api --method POST "repos/$GITHUB_REPOSITORY/pages/builds"'
    assert script in _trigger_paths(workflow)
    upload = jobs["site-build"]["steps"][-1]
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"]["name"] == jobs["deploy"]["steps"][2]["with"]["name"]
    assert upload["with"]["include-hidden-files"] is True


def test_an_older_site_never_replaces_a_newer_one() -> None:
    """Runs of the site share one group, and a newer run cancels the older."""
    assert _workflow()["concurrency"] == {"group": "site", "cancel-in-progress": True}


def test_publication_checks_the_generated_and_offline_atlas() -> None:
    """Both editions must pass before the website artifact can be uploaded."""
    workflow = _workflow()
    assert {
        "scripts/atlas/**",
        "scripts/atlas_sections.py",
        "scripts/build_sensory_atlas.py",
        "scripts/generated_header.py",
    } <= _trigger_paths(workflow)
    steps = workflow["jobs"]["site-build"]["steps"]
    upload = next(
        i
        for i, step in enumerate(steps)
        if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    commands = [
        line.strip()
        for step in steps[:upload]
        if "if" not in step and not step.get("continue-on-error")
        for line in step.get("run", "").splitlines()
    ]
    assert "python scripts/atlas_sections.py" in commands
    assert "python -m tools.public_atlas_site --check --site docs/site" in commands
    assert any(line.startswith("python scripts/build_sensory_atlas.py ") for line in commands)
