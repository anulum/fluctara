#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CI Workflow Modularity Audit
"""Reject incomplete, oversized, unpinned or bypassed workflow ownership."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.ci_workflow_inventory import (
    REPOSITORY_ROOT,
    WorkflowPolicy,
    governed_workflow_paths,
    load_ci_workflow_policy,
    workflow_path_for_job,
)

_PINNED_ACTION = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
_PINNED_IMAGE = re.compile(r"^[^\s]+@sha256:[0-9a-f]{64}$")
_RUNNER_AUDIT = "step-security/harden-runner@"
_PUBLIC_EVENT = "toJSON(github.event.repository.private) == 'false'"
_READ_ONLY_PERMISSIONS = {"contents": "read"}


def _load_workflow(path: Path) -> dict[str, Any]:
    """Load YAML while preserving the special key ``on`` as text."""
    loader = yaml.BaseLoader(path.read_text(encoding="utf-8"))
    try:
        payload = loader.get_single_data()
    finally:
        loader.dispose()
    if not isinstance(payload, dict):
        raise ValueError(f"workflow must be a mapping: {path}")
    return payload


def _needs(job: dict[str, Any]) -> list[str]:
    """Normalise a scalar or sequence ``needs`` value."""
    value = job.get("needs", [])
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    raise ValueError(f"job needs must be a string or string list: {value!r}")


def _measure(path: Path) -> tuple[int, int]:
    """Return physical lines and UTF-8 bytes."""
    text = path.read_text(encoding="utf-8")
    return len(text.splitlines()), len(text.encode("utf-8"))


def _job_text(path: Path, job_id: str) -> str:
    """Return one raw top-level job block."""
    match = re.search(
        rf"^  {re.escape(job_id)}:\s*$.*?(?=^  [A-Za-z0-9_-]+:\s*$|\Z)",
        path.read_text(encoding="utf-8"),
        flags=re.MULTILINE | re.DOTALL,
    )
    if match is None:
        raise ValueError(f"workflow job not found: {job_id}")
    return match.group(0)


def _check_action_pins(workflow: dict[str, Any], path: Path, errors: list[str]) -> None:
    """Require public egress auditing and immutable action and service references."""
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        errors.append(f"{path}: jobs must be a mapping")
        return
    for job_id, job in jobs.items():
        if not isinstance(job, dict):
            continue
        references: list[str] = []
        if isinstance(job.get("uses"), str):
            references.append(job["uses"])
        steps = job.get("steps", [])
        if "runs-on" in job:
            first = steps[0] if isinstance(steps, list) and steps else None
            if (
                not isinstance(first, dict)
                or not isinstance(first.get("uses"), str)
                or not first["uses"].startswith(_RUNNER_AUDIT)
                or first.get("if") != _PUBLIC_EVENT
                or first.get("with") != {"egress-policy": "audit"}
                or "continue-on-error" in first
            ):
                errors.append(
                    f"{path}: job {job_id} must start with public-only runner egress auditing"
                )
        if isinstance(steps, list):
            references.extend(
                step["uses"]
                for step in steps
                if isinstance(step, dict) and isinstance(step.get("uses"), str)
            )
        for reference in references:
            if reference.startswith("./"):
                if not reference.startswith("./.github/workflows/"):
                    errors.append(f"{path}: job {job_id} has invalid local action {reference}")
            elif not _PINNED_ACTION.fullmatch(reference):
                errors.append(f"{path}: job {job_id} has unpinned action {reference}")
        services = job.get("services", {})
        if isinstance(services, dict):
            for service_id, service in services.items():
                image = service.get("image") if isinstance(service, dict) else None
                if isinstance(image, str) and not _PINNED_IMAGE.fullmatch(image):
                    errors.append(
                        f"{path}: job {job_id} service {service_id} has unpinned image {image}"
                    )


def _check_no_direct_coordinator_readers(errors: list[str]) -> None:
    """Keep contracts bound to the distributed inventory, not one YAML file."""
    allowed = {
        REPOSITORY_ROOT / "tools/audit_ci_workflow_modularity.py",
        REPOSITORY_ROOT / "tools/ci_workflow_inventory.py",
        REPOSITORY_ROOT / "tests/unit/test_ci_workflow_modularity.py",
    }
    literal = ".github/workflows/ci.yml"
    for root_name in ("tests", "tools", "scripts"):
        root = REPOSITORY_ROOT / root_name
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            if path in allowed:
                continue
            if literal in path.read_text(encoding="utf-8"):
                errors.append(f"{path}: use the distributed workflow inventory")


def _check_artifact_flows(policy: WorkflowPolicy, errors: list[str]) -> None:
    """Prove cross-category artefact producers precede their consumer."""
    categories = {item["id"]: item for item in policy["categories"]}
    for flow in policy["artifact_flows"]:
        consumer = categories.get(flow["consumer_category"])
        if consumer is None:
            errors.append(f"artifact flow {flow['id']} has an unknown consumer category")
            continue
        if flow["consumer_job"] not in consumer["jobs"]:
            errors.append(f"artifact flow {flow['id']} consumer ownership is incorrect")
        if consumer["caller_needs"] != flow["producer_categories"]:
            errors.append(f"artifact flow {flow['id']} caller dependencies are incorrect")
        producer_jobs = [
            job
            for category_id in flow["producer_categories"]
            for job in categories[category_id]["jobs"]
        ]
        if not set(flow["producer_jobs"]).issubset(producer_jobs):
            errors.append(f"artifact flow {flow['id']} producer ownership is incorrect")
        for job_id in flow["producer_jobs"]:
            text = _job_text(workflow_path_for_job(job_id), job_id)
            if "actions/upload-artifact@" not in text or "name: coverage-data-" not in text:
                errors.append(f"artifact flow {flow['id']} producer {job_id} does not upload data")
        consumer_text = _job_text(workflow_path_for_job(flow["consumer_job"]), flow["consumer_job"])
        if (
            "actions/download-artifact@" not in consumer_text
            or f"pattern: {flow['artifact_pattern']}" not in consumer_text
            or f"ne {flow['expected_files']} ]" not in consumer_text
        ):
            errors.append(f"artifact flow {flow['id']} consumer contract is incomplete")


def audit_ci_workflow_modularity(policy: WorkflowPolicy | None = None) -> list[str]:
    """Return deterministic violations of the distributed workflow contract."""
    resolved = load_ci_workflow_policy() if policy is None else policy
    errors: list[str] = []
    if resolved.get("schema") != "fluctara.ci-workflow-inventory.v1":
        errors.append("CI workflow policy schema is unsupported")
    if resolved.get("schema_version") != 1:
        errors.append("CI workflow policy schema_version must equal 1")

    limits = resolved["limits"]
    categories = resolved["categories"]
    standalone = resolved["standalone_workflows"]
    if len(categories) > limits["max_reusable_workflows"]:
        errors.append("CI reusable workflow count exceeds repository policy")
    category_ids = [item["id"] for item in categories]
    if len(category_ids) != len(set(category_ids)):
        errors.append("CI category identifiers must be unique")
    for item in [*categories, *standalone]:
        if item["taxonomy_category"] not in range(1, 12):
            errors.append(f"workflow owner {item['id']} has an invalid taxonomy category")

    expected_paths = set(governed_workflow_paths(resolved))
    workflow_root = REPOSITORY_ROOT / ".github/workflows"
    physical_paths = {*workflow_root.glob("*.yml"), *workflow_root.glob("*.yaml")}
    if physical_paths != expected_paths:
        errors.append("physical workflows do not match the versioned inventory")

    coordinator_path = REPOSITORY_ROOT / resolved["coordinator"]
    coordinator_lines, coordinator_bytes = _measure(coordinator_path)
    if coordinator_lines > limits["coordinator_max_lines"]:
        errors.append(f"{coordinator_path}: coordinator line limit exceeded")
    if coordinator_bytes > limits["coordinator_max_bytes"]:
        errors.append(f"{coordinator_path}: coordinator byte limit exceeded")
    coordinator = _load_workflow(coordinator_path)
    if set(coordinator) - {"name", "on", "permissions", "concurrency", "jobs"}:
        errors.append("CI coordinator contains policy outside its allowed surface")
    if coordinator.get("permissions") != _READ_ONLY_PERMISSIONS:
        errors.append("CI coordinator must retain read-only contents permission")
    triggers = coordinator.get("on")
    if not isinstance(triggers, dict) or list(triggers) != resolved["coordinator_triggers"]:
        errors.append("CI coordinator triggers differ from the versioned policy")
    coordinator_jobs = coordinator.get("jobs", {})
    if not isinstance(coordinator_jobs, dict):
        return [*errors, "CI coordinator jobs must be a mapping"]
    expected_coordinator_jobs = {*category_ids, resolved["required_gate"]}
    if set(coordinator_jobs) != expected_coordinator_jobs:
        errors.append("CI coordinator jobs differ from category calls plus required gate")

    owned_jobs: dict[str, str] = {}
    for category in categories:
        category_id = category["id"]
        path = REPOSITORY_ROOT / category["workflow"]
        lines, size = _measure(path)
        if lines > limits["reusable_max_lines"]:
            errors.append(f"{path}: reusable workflow line limit exceeded")
        if size > limits["reusable_max_bytes"]:
            errors.append(f"{path}: reusable workflow byte limit exceeded")
        workflow = _load_workflow(path)
        trigger = workflow.get("on")
        if not isinstance(trigger, dict) or set(trigger) != {"workflow_call"}:
            errors.append(f"{path}: reusable workflow must expose only workflow_call")
        if workflow.get("permissions") != _READ_ONLY_PERMISSIONS:
            errors.append(f"{path}: reusable workflow must retain read-only permission")
        jobs = workflow.get("jobs", {})
        if not isinstance(jobs, dict):
            errors.append(f"{path}: jobs must be a mapping")
            continue
        if list(jobs) != category["jobs"]:
            errors.append(f"{path}: job order or ownership differs from policy")
        for job_id, job in jobs.items():
            if job_id in owned_jobs:
                errors.append(f"CI job {job_id} is duplicated across workflow owners")
            owned_jobs[job_id] = category_id
            if not isinstance(job, dict):
                errors.append(f"{path}: job {job_id} must be a mapping")
                continue
            external = set(_needs(job)) - set(category["jobs"])
            if external:
                errors.append(f"{path}: job {job_id} has cross-category needs {sorted(external)}")
            if job_id in resolved["optional_jobs"] and not (
                "if" in job or job.get("continue-on-error") == "true"
            ):
                errors.append(f"{path}: optional job {job_id} lacks explicit semantics")
        caller = coordinator_jobs.get(category_id)
        if not isinstance(caller, dict):
            errors.append(f"CI coordinator is missing reusable call {category_id}")
        else:
            if set(caller) - {"uses", "needs", "with", "secrets", "if", "permissions"}:
                errors.append(f"CI coordinator call {category_id} contains executable steps")
            if caller.get("uses") != f"./{category['workflow']}":
                errors.append(f"CI coordinator call {category_id} targets the wrong revision")
            if _needs(caller) != category["caller_needs"]:
                errors.append(f"CI coordinator call {category_id} has incorrect dependencies")
        _check_action_pins(workflow, path, errors)

    for owner in standalone:
        path = REPOSITORY_ROOT / owner["workflow"]
        workflow = _load_workflow(path)
        triggers = workflow.get("on")
        if not isinstance(triggers, dict) or list(triggers) != owner["triggers"]:
            errors.append(f"{path}: standalone triggers differ from policy")
        jobs = workflow.get("jobs", {})
        if not isinstance(jobs, dict) or list(jobs) != owner["jobs"]:
            errors.append(f"{path}: standalone job ownership differs from policy")
            continue
        for job_id in jobs:
            if job_id in owned_jobs:
                errors.append(f"CI job {job_id} is duplicated across workflow owners")
            owned_jobs[job_id] = owner["id"]
        _check_action_pins(workflow, path, errors)

    declared_jobs = [job for item in categories for job in item["jobs"]]
    if set(declared_jobs) != set(resolved["job_order"]) or len(declared_jobs) != len(
        resolved["job_order"]
    ):
        errors.append("distributed CI job inventory is incomplete or duplicated")
    if not set(resolved["optional_jobs"]).issubset(resolved["job_order"]):
        errors.append("optional CI job inventory contains an undeclared job")

    gate_id = resolved["required_gate"]
    gate = coordinator_jobs.get(gate_id)
    if not isinstance(gate, dict):
        errors.append(f"CI coordinator is missing required gate {gate_id}")
    else:
        if _needs(gate) != category_ids:
            errors.append("required CI gate does not aggregate every category exactly once")
        if gate.get("if") != "always()":
            errors.append("required CI gate must run with if: always()")
        gate_text = _job_text(coordinator_path, gate_id)
        if "toJSON(needs)" not in gate_text or 'value["result"] != "success"' not in gate_text:
            errors.append("required CI gate does not fail closed over every category result")
    _check_action_pins(coordinator, coordinator_path, errors)
    _check_artifact_flows(resolved, errors)
    _check_no_direct_coordinator_readers(errors)
    return errors


def main() -> int:
    """Print violations and return a shell-compatible status."""
    errors = audit_ci_workflow_modularity()
    if errors:
        for error in errors:
            print(error)
        return 1
    policy = load_ci_workflow_policy()
    print(
        "CI workflow modularity passed: "
        f"{len(policy['categories'])} reusable categories, "
        f"{len(policy['job_order'])} exclusively owned CI jobs, "
        f"{len(policy['standalone_workflows'])} standalone workflows, "
        f"stable {policy['required_gate']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["audit_ci_workflow_modularity", "main"]
