# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Static gate on the contract between what a job installs and runs
"""Prove each CI job can run what it invokes, without needing a runner.

A job that has never executed is not a job that passes, and the faults that hide
in one are not syntax errors: `actionlint` accepts a job that installs a narrow
requirement tier and then invokes a module that tier does not carry, and accepts
a job that runs the repository tests without ever exposing the package. Both are
contracts between what a job installs and what a job runs, and nothing checks
them until the job runs — which, for work kept unpublished, may be never.

Three contracts, all readable from the YAML and the lockfiles:

1. **Every `python -m <module>` a job invokes is pinned by a requirement file
   that same job installs.** The standard library is exempt because it always
   exists; a module that lives in this repository is exempt from the lockfile and
   instead requires the job to expose the package.
2. **A job that runs the repository tests exposes the package**, by an editable
   install, a built wheel, or a `PYTHONPATH` written into the step environment.
   Without one the shared `conftest.py` cannot import what it tests.
3. **An action pinned in more than one workflow carries one version.** Divergence
   here means two jobs that look identical are not, and the difference surfaces
   as a failure in whichever job was forgotten.

This is a gate, not a report: everything it reads is committed, so it belongs in
CI and in the local pre-push surface. What legitimately differs between a
workstation and a runner is a separate question, and this deliberately says
nothing about it.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import yaml

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.ci_workflow_inventory import REPOSITORY_ROOT, governed_workflow_paths

#: Matches an interpreter invoking a module, capturing the module path.
MODULE_INVOCATION: Final = re.compile(r"\bpython3?\s+-m\s+([A-Za-z_][A-Za-z0-9_.]*)")

#: Matches a requirement file a job installs.
REQUIREMENT_INSTALL: Final = re.compile(r"pip\s+install[^\n]*?-r\s+(\S+)")

#: Matches a distribution name at the start of a lockfile entry.
LOCKED_DISTRIBUTION: Final = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*==", re.M)

#: Matches an action reference, capturing the action and the pinned revision.
ACTION_REFERENCE: Final = re.compile(r"^([^@\s]+)@([0-9a-f]{40})$")

#: Modules that are always available and need no pin.
#:
#: `pip` and `setuptools` ship with the environment an action provisions, and the
#: standard library is asked for by name rather than listed here.
ALWAYS_AVAILABLE: Final = frozenset({"pip", "setuptools", "wheel"})

#: How a job may expose this repository's package to an interpreter.
#:
#: Three mechanisms are in use here and all three are real. Recognising only the
#: editable install is how a gate reports healthy jobs as broken: a job that runs
#: from the repository root gets the root on `sys.path` for free, both from
#: `python -m` and from pytest's rootdir handling, and this repository keeps
#: importable `fluctara/` and `tools/` packages at the root for exactly that.
#: That fourth mechanism is checked separately, because it depends on where the
#: step runs rather than on what the step says.
EXPOSURE_PATTERNS: Final = (
    re.compile(r"pip\s+install\s+(?:--?\S+\s+)*-e\s+\."),
    re.compile(r"pip\s+install\s+[^\n]*\.whl"),
    re.compile(r"PYTHONPATH=[^\n]*>>\s*\"?\$GITHUB_ENV"),
)

#: How a job says it runs the repository's tests.
TEST_INVOCATIONS: Final = (
    re.compile(r"\bpytest\s+tests\b"),
    re.compile(r"\bpython3?\s+-m\s+pytest\b"),
)


@dataclass(frozen=True)
class Job:
    """One workflow job, reduced to what the contracts need.

    Attributes
    ----------
    workflow:
        Path of the workflow declaring it, relative to the repository.
    job_id:
        Identifier the workflow gives it.
    script:
        Every `run:` block the job contains, joined.
    actions:
        Action references the job uses, in declaration order.
    runs_at_root:
        Whether every `run:` step executes in the repository root, which is what
        puts the root on `sys.path` and makes the root packages importable.
    """

    workflow: str
    job_id: str
    script: str
    actions: tuple[str, ...]
    runs_at_root: bool

    def modules(self) -> set[str]:
        """Return the top-level modules the job invokes with `-m`.

        Returns
        -------
        set of str
            One entry per distinct module, reduced to its top-level name because
            that is what a distribution provides.
        """
        return {found.split(".")[0] for found in MODULE_INVOCATION.findall(self.script)}

    def requirement_files(self) -> set[str]:
        """Return the requirement files the job installs.

        Returns
        -------
        set of str
            Paths as written in the job, unexpanded.
        """
        return set(REQUIREMENT_INSTALL.findall(self.script))

    def exposes_package(self, root_packages: bool) -> bool:
        """Report whether the job makes this repository's package importable.

        Parameters
        ----------
        root_packages:
            Whether the repository keeps importable packages at its root, which
            only helps a job whose steps run there.

        Returns
        -------
        bool
            True when the job installs the package editable, installs a wheel,
            writes a `PYTHONPATH` into the step environment, or runs from the
            repository root while the root carries importable packages.
        """
        if any(pattern.search(self.script) for pattern in EXPOSURE_PATTERNS):
            return True
        return root_packages and self.runs_at_root

    def runs_repository_tests(self) -> bool:
        """Report whether the job runs the repository's test suite.

        Returns
        -------
        bool
            True when the job invokes pytest over the repository's tests.
        """
        return any(pattern.search(self.script) for pattern in TEST_INVOCATIONS)


def _defaults_directory(container: dict[str, Any]) -> str | None:
    """Return a `defaults.run.working-directory` when one is declared.

    Parameters
    ----------
    container:
        A workflow or a job mapping, already known to be a mapping.

    Returns
    -------
    str or None
        The declared directory, or ``None`` when the container declares none.
    """
    run = container.get("defaults", {})
    run = run.get("run", {}) if isinstance(run, dict) else {}
    directory = run.get("working-directory") if isinstance(run, dict) else None
    return str(directory) if isinstance(directory, str) else None


def root_packages_exist() -> bool:
    """Report whether the repository keeps importable packages at its root.

    Returns
    -------
    bool
        True when both root packages this repository relies on are present. The
        mechanism is verified rather than assumed: if the root shim were removed,
        every job depending on it would need another exposure and this gate would
        start saying so.
    """
    return all((REPOSITORY_ROOT / name / "__init__.py").is_file() for name in ("fluctara", "tools"))


def read_jobs(paths: tuple[Path, ...]) -> list[Job]:
    """Read every job from the given workflows.

    Parameters
    ----------
    paths:
        Workflow files to read.

    Returns
    -------
    list of Job
        One entry per job, in workflow then declaration order.

    Raises
    ------
    SystemExit
        If a workflow cannot be parsed. A gate that skipped an unreadable
        workflow would report a clean result for a file it never examined.
    """
    jobs: list[Job] = []
    for path in paths:
        try:
            document: Any = yaml.safe_load(path.read_text())
        except yaml.YAMLError as error:
            raise SystemExit(f"{path}: workflow could not be parsed: {error}") from error
        if not isinstance(document, dict) or not isinstance(document.get("jobs"), dict):
            raise SystemExit(f"{path}: workflow declares no jobs mapping")
        try:
            relative = str(path.relative_to(REPOSITORY_ROOT))
        except ValueError:
            relative = path.name
        for job_id, job in document["jobs"].items():
            if not isinstance(job, dict):
                continue
            raw_steps = job.get("steps")
            steps: list[Any] = raw_steps if isinstance(raw_steps, list) else []
            script = "\n".join(
                str(step["run"]) for step in steps if isinstance(step, dict) and "run" in step
            )
            elsewhere = _defaults_directory(document) or _defaults_directory(job)
            runs_at_root = elsewhere is None and not any(
                isinstance(step, dict) and "run" in step and "working-directory" in step
                for step in steps
            )
            actions = [step["uses"] for step in steps if isinstance(step, dict) and "uses" in step]
            if isinstance(job.get("uses"), str):
                actions.append(job["uses"])
            jobs.append(
                Job(
                    workflow=relative,
                    job_id=str(job_id),
                    script=script,
                    actions=tuple(str(action) for action in actions),
                    runs_at_root=runs_at_root,
                )
            )
    return jobs


def locked_distributions(requirement_file: Path) -> set[str]:
    """Return the distributions a requirement file pins.

    Parameters
    ----------
    requirement_file:
        Lockfile to read.

    Returns
    -------
    set of str
        Distribution names normalised the way a module name would be, so a
        lookup does not fail on the difference between a hyphen and an
        underscore.
    """
    if not requirement_file.is_file():
        return set()
    return {
        name.lower().replace("-", "_")
        for name in LOCKED_DISTRIBUTION.findall(requirement_file.read_text())
    }


def repository_modules() -> set[str]:
    """Return the top-level modules this repository itself provides.

    Returns
    -------
    set of str
        Importable names that come from the working tree rather than a pin.
    """
    modules = {path.name for path in (REPOSITORY_ROOT / "src").iterdir() if path.is_dir()}
    modules.add("tools")
    return modules


def check_module_pins(job: Job, local: set[str], root_packages: bool) -> list[str]:
    """Check that every module the job invokes is available to it.

    Parameters
    ----------
    job:
        The job to check.
    local:
        Modules this repository provides.
    root_packages:
        Whether the repository keeps importable packages at its root.

    Returns
    -------
    list of str
        One finding per module the job invokes but cannot import.
    """
    findings: list[str] = []
    available: set[str] = set()
    for name in job.requirement_files():
        available |= locked_distributions(REPOSITORY_ROOT / name)
    for module in sorted(job.modules()):
        normalised = module.lower().replace("-", "_")
        if module in sys.stdlib_module_names or normalised in ALWAYS_AVAILABLE:
            continue
        if module in local:
            if not job.exposes_package(root_packages):
                findings.append(
                    f"{job.workflow}: job {job.job_id} runs `python -m {module}` "
                    "without exposing the package"
                )
            continue
        if normalised not in available:
            findings.append(
                f"{job.workflow}: job {job.job_id} runs `python -m {module}` "
                "but installs no requirement file pinning it"
            )
    return findings


def check_test_exposure(job: Job, root_packages: bool) -> list[str]:
    """Check that a job running the repository tests exposes the package.

    Parameters
    ----------
    job:
        The job to check.
    root_packages:
        Whether the repository keeps importable packages at its root.

    Returns
    -------
    list of str
        A single finding when the job runs the tests without exposing the
        package, otherwise empty.
    """
    if job.runs_repository_tests() and not job.exposes_package(root_packages):
        return [
            f"{job.workflow}: job {job.job_id} runs the repository tests "
            "without exposing the package"
        ]
    return []


def check_action_agreement(jobs: list[Job]) -> list[str]:
    """Check that an action used in more than one workflow is pinned once.

    Parameters
    ----------
    jobs:
        Every job read.

    Returns
    -------
    list of str
        One finding per action pinned to more than one revision.
    """
    revisions: dict[str, set[str]] = {}
    for job in jobs:
        for reference in job.actions:
            found = ACTION_REFERENCE.match(reference)
            if found is not None:
                revisions.setdefault(found.group(1), set()).add(found.group(2))
    return [
        f"action {action} is pinned to {len(seen)} different revisions: "
        + ", ".join(sorted(revision[:12] for revision in seen))
        for action, seen in sorted(revisions.items())
        if len(seen) > 1
    ]


def audit_ci_environment(paths: tuple[Path, ...] | None = None) -> list[str]:
    """Return every way a job could not run what it invokes.

    Parameters
    ----------
    paths:
        Workflows to read; the governed set by default.

    Returns
    -------
    list of str
        Findings, empty when every contract holds.
    """
    jobs = read_jobs(governed_workflow_paths() if paths is None else paths)
    local = repository_modules()
    root_packages = root_packages_exist()
    findings: list[str] = []
    for job in jobs:
        findings.extend(check_module_pins(job, local, root_packages))
        findings.extend(check_test_exposure(job, root_packages))
    findings.extend(check_action_agreement(jobs))
    return findings


def main(argv: list[str] | None = None) -> int:
    """Report whether every job can run what it invokes.

    Parameters
    ----------
    argv:
        Arguments to parse; the process arguments by default. Named so a test
        can call this without inheriting the test runner's own command line.

    Returns
    -------
    int
        Zero when every contract holds, one otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    findings = audit_ci_environment()
    for finding in findings:
        print(f"  {finding}")
    if findings:
        print(f"\nCI environment gate: FAIL ({len(findings)} contracts broken)")
        return 1
    print("CI environment gate: PASS (every job can run what it invokes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
