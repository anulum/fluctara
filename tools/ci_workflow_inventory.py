# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CI Workflow Inventory
"""Read distributed workflow ownership as one ordered compatibility surface."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TypedDict, cast

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
CI_WORKFLOW_POLICY = REPOSITORY_ROOT / "tools/ci_workflow_policy.json"


class WorkflowCategory(TypedDict):
    """One reusable workflow and the jobs it owns exclusively."""

    id: str
    taxonomy_category: int
    workflow: str
    caller_needs: list[str]
    jobs: list[str]


class StandaloneWorkflow(TypedDict):
    """One cohesive directly triggered workflow outside the CI graph."""

    id: str
    taxonomy_category: int
    workflow: str
    triggers: list[str]
    jobs: list[str]


class ArtifactFlow(TypedDict):
    """One ordered cross-category artifact producer/consumer contract."""

    id: str
    consumer_category: str
    consumer_job: str
    producer_categories: list[str]
    producer_jobs: list[str]
    artifact_pattern: str
    expected_files: int


class WorkflowLimits(TypedDict):
    """Repository-local limits preventing workflow GodFiles."""

    coordinator_max_lines: int
    coordinator_max_bytes: int
    reusable_max_lines: int
    reusable_max_bytes: int
    max_reusable_workflows: int


class WorkflowPolicy(TypedDict):
    """Complete versioned workflow ownership and graph contract."""

    schema: str
    schema_version: int
    coordinator: str
    coordinator_triggers: list[str]
    required_gate: str
    limits: WorkflowLimits
    categories: list[WorkflowCategory]
    standalone_workflows: list[StandaloneWorkflow]
    job_order: list[str]
    optional_jobs: list[str]
    artifact_flows: list[ArtifactFlow]


def load_ci_workflow_policy() -> WorkflowPolicy:
    """Load the versioned workflow policy, refusing a non-object root."""
    payload = json.loads(CI_WORKFLOW_POLICY.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("CI workflow policy must be a JSON object")
    return cast(WorkflowPolicy, payload)


def reusable_workflow_paths(policy: WorkflowPolicy | None = None) -> tuple[Path, ...]:
    """Return reusable workflows in declared category order."""
    resolved = load_ci_workflow_policy() if policy is None else policy
    return tuple(REPOSITORY_ROOT / item["workflow"] for item in resolved["categories"])


def governed_workflow_paths(policy: WorkflowPolicy | None = None) -> tuple[Path, ...]:
    """Return the coordinator, reusable categories and standalone workflows."""
    resolved = load_ci_workflow_policy() if policy is None else policy
    paths = [REPOSITORY_ROOT / resolved["coordinator"], *reusable_workflow_paths(resolved)]
    paths.extend(REPOSITORY_ROOT / item["workflow"] for item in resolved["standalone_workflows"])
    return tuple(paths)


def _job_blocks(workflow: str) -> dict[str, str]:
    """Extract top-level job blocks without normalising executable YAML."""
    lines = workflow.splitlines(keepends=True)
    starts: list[tuple[int, str]] = []
    jobs_seen = False
    for index, line in enumerate(lines):
        if line.rstrip("\n") == "jobs:":
            jobs_seen = True
            continue
        match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if jobs_seen and match:
            starts.append((index, match.group(1)))
    blocks: dict[str, str] = {}
    for position, (start, job_id) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        if job_id in blocks:
            raise ValueError(f"CI job appears multiple times in one workflow: {job_id}")
        blocks[job_id] = "".join(lines[start:end]).strip("\n")
    return blocks


def read_ci_workflow_source() -> str:
    """Reconstruct historical CI job order from executable reusable files."""
    policy = load_ci_workflow_policy()
    coordinator = (REPOSITORY_ROOT / policy["coordinator"]).read_text(encoding="utf-8")
    prefix, separator, _jobs = coordinator.partition("jobs:\n")
    if not separator:
        raise ValueError("CI coordinator is missing jobs")
    blocks: dict[str, str] = {}
    for path in reusable_workflow_paths(policy):
        for job_id, block in _job_blocks(path.read_text(encoding="utf-8")).items():
            if job_id in blocks:
                raise ValueError(f"CI job appears in multiple reusable workflows: {job_id}")
            blocks[job_id] = block
    coordinator_blocks = _job_blocks(coordinator)
    gate_id = policy["required_gate"]
    if gate_id not in coordinator_blocks:
        raise ValueError(f"CI coordinator is missing required gate {gate_id}")
    missing = set(policy["job_order"]) - blocks.keys()
    if missing:
        raise ValueError(f"CI workflow inventory is missing jobs: {sorted(missing)}")
    ordered = [blocks[job_id] for job_id in policy["job_order"]]
    ordered.append(coordinator_blocks[gate_id])
    return prefix + "jobs:\n" + "\n\n".join(ordered) + "\n"


def workflow_path_for_job(job_id: str) -> Path:
    """Resolve the one physical workflow owning ``job_id``."""
    policy = load_ci_workflow_policy()
    for category in policy["categories"]:
        if job_id in category["jobs"]:
            return REPOSITORY_ROOT / category["workflow"]
    for standalone in policy["standalone_workflows"]:
        if job_id in standalone["jobs"]:
            return REPOSITORY_ROOT / standalone["workflow"]
    if job_id == policy["required_gate"]:
        return REPOSITORY_ROOT / policy["coordinator"]
    raise KeyError(job_id)


__all__ = [
    "CI_WORKFLOW_POLICY",
    "REPOSITORY_ROOT",
    "ArtifactFlow",
    "StandaloneWorkflow",
    "WorkflowCategory",
    "WorkflowLimits",
    "WorkflowPolicy",
    "governed_workflow_paths",
    "load_ci_workflow_policy",
    "read_ci_workflow_source",
    "reusable_workflow_paths",
    "workflow_path_for_job",
]
