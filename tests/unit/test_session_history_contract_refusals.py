# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every refusal of the session history write contracts
"""Annotation and offline sync contracts refuse each malformed write by name.

Summaries, outcome pairs, adverse severity, sync payloads and sync batches each
refuse their own fault and accept the shapes they bound.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.history.contracts import (
    AdverseSeverity,
    HistoryAnnotationCreate,
    HistoryAnnotationKind,
    HistorySyncAction,
    HistorySyncOperation,
    HistorySyncRequest,
)

NOTE: dict[str, Any] = {
    "idempotency_key": "note-1",
    "kind": "note",
    "summary": "A note.",
    "observed_at": "2026-11-21T08:00:00Z",
}


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ({"summary": " \t "}, "summary cannot be blank"),
        (
            {"outcome_value": 3, "outcome_unit": "five_point_scale"},
            "outcome value and unit require kind=outcome",
        ),
        ({"outcome_unit": "five_point_scale"}, "outcome value and unit require kind=outcome"),
        (
            {"kind": "outcome", "outcome_value": 3},
            "outcome value and unit must be supplied together",
        ),
        (
            {"kind": "outcome", "outcome_unit": "five_point_scale"},
            "outcome value and unit must be supplied together",
        ),
        ({"severity": "mild"}, "severity requires kind=adverse"),
        (
            {"kind": "outcome", "severity": "mild", "outcome_value": 1, "outcome_unit": "u"},
            "severity",
        ),
    ],
)
def test_annotations_refuse_fields_their_kind_does_not_carry(
    mutation: dict[str, Any], message: str
) -> None:
    """Blank text, half or misplaced outcomes and misplaced severity are refused."""
    with pytest.raises(ValidationError, match=message):
        HistoryAnnotationCreate.model_validate({**NOTE, **mutation})


def test_annotations_accept_each_kind_with_its_own_fields() -> None:
    """A note is stripped, an outcome keeps its pair and an adverse note its severity."""
    note = HistoryAnnotationCreate.model_validate({**NOTE, "summary": "  A note.  "})
    assert note.summary == "A note."
    outcome = HistoryAnnotationCreate.model_validate(
        {**NOTE, "kind": "outcome", "outcome_value": 4, "outcome_unit": "five_point_scale"}
    )
    assert (outcome.outcome_value, outcome.outcome_unit) == (4, "five_point_scale")
    adverse = HistoryAnnotationCreate.model_validate(
        {**NOTE, "kind": "adverse", "severity": "moderate"}
    )
    assert adverse.kind is HistoryAnnotationKind.ADVERSE
    assert adverse.severity is AdverseSeverity.MODERATE
    assert adverse.observed_at == datetime(2026, 11, 21, 8, tzinfo=UTC)


def test_sync_operations_carry_an_annotation_exactly_when_they_add_one() -> None:
    """An add needs its annotation; a deletion refuses one."""
    operation = {"operation_id": "op-1", "history_id": "history-1", "expected_revision": 1}
    for action, annotation in (("add_annotation", None), ("delete_history", NOTE)):
        with pytest.raises(ValidationError, match="annotation payload must match add_annotation"):
            HistorySyncOperation.model_validate(
                {**operation, "action": action, "annotation": annotation}
            )
    added = HistorySyncOperation.model_validate(
        {**operation, "action": "add_annotation", "annotation": NOTE}
    )
    assert added.annotation is not None
    deleted = HistorySyncOperation.model_validate({**operation, "action": "delete_history"})
    assert deleted.action is HistorySyncAction.DELETE_HISTORY


def test_sync_batches_refuse_a_repeated_operation_id() -> None:
    """Two operations with one identity are ambiguous and refused; distinct ones are kept."""
    operation = {
        "operation_id": "op-1",
        "history_id": "history-1",
        "action": "delete_history",
        "expected_revision": 1,
    }
    with pytest.raises(ValidationError, match="operation_id values must be unique"):
        HistorySyncRequest.model_validate({"device_id": "device-1", "operations": [operation] * 2})
    batch = HistorySyncRequest.model_validate(
        {
            "device_id": "device-1",
            "operations": [operation, {**operation, "operation_id": "op-2"}],
        }
    )
    assert [item.operation_id for item in batch.operations] == ["op-1", "op-2"]
