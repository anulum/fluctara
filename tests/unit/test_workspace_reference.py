# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Workspace reference contract tests
"""Validate public reference contracts without implying content or execution rights."""

from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.contracts.workspace_reference import WorkspaceInspection, WorkspaceReference


def pointer(**changes: Any) -> dict[str, Any]:
    """Construct a syntactically valid pointer; store resolution verifies its hash separately."""
    return {
        "schema_version": "fluctara.workspace-reference.v1",
        "kind": "source",
        "authority": "soundscape",
        "id": "procedural-gentle-rain",
        "version": "1",
        "sha256": "a" * 64,
        **changes,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": "unknown"},
        {"kind": "project"},
        {"authority": "unknown"},
        {"id": ""},
        {"sha256": "SHA256:invalid"},
        {"version": 1},
        {"extra": True},
    ],
)
def test_closed_reference_rejects_invalid_wire_fields(change: dict[str, Any]) -> None:
    """Malformed pointers fail before they can reach custody lookup."""
    with pytest.raises(ValidationError):
        WorkspaceReference.model_validate(pointer(**change))


@pytest.mark.parametrize("version", ["0", "01", "1.5", "9007199254740992", "١", "latest"])
def test_project_revision_is_exact_and_safe(version: str) -> None:
    """Reject aliases, Unicode digits and revisions that cannot round-trip in JavaScript."""
    with pytest.raises(ValidationError):
        WorkspaceReference.model_validate(
            pointer(authority="cosmic-lab", kind="project", version=version)
        )


def test_projection_preserves_units_and_refuses_inconsistent_authority() -> None:
    """Inspectors cannot change artifact class, imply execution or round nanoseconds."""
    reference = WorkspaceReference.model_validate(pointer())
    data: dict[str, Any] = {
        "reference": reference,
        "artifact": "procedural_source",
        "lifecycle": "active",
        "duration_ns": "9007199254740993123",
    }
    projected = WorkspaceInspection.model_validate(data)
    assert projected.duration_ns == "9007199254740993123"
    assert WorkspaceInspection.model_validate_json(projected.model_dump_json()) == projected
    changes: list[dict[str, Any]] = [
        {"artifact": "compiled_ir"},
        {"duration_ns": None},
        {"execution_authorised": True},
        {"execution_authorised": 0},
    ]
    for change in changes:
        with pytest.raises(ValidationError):
            WorkspaceInspection.model_validate({**data, **change})
    project = WorkspaceReference.model_validate(
        pointer(authority="cosmic-lab", kind="project", version="2")
    )
    with pytest.raises(ValidationError):
        WorkspaceInspection(
            reference=project, artifact="exploration_revision", lifecycle="withdrawn"
        )
    assert (
        WorkspaceInspection(
            reference=project, artifact="exploration_revision", lifecycle="active"
        ).duration_ns
        is None
    )
    with pytest.raises(ValidationError):
        WorkspaceReference.model_validate(
            pointer(authority="session-history", kind="render", version="2")
        )
