# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy-rights coordinator and receipt contracts
"""Coordinator execution, export rehydration and receipt-validation contracts.

The coordinator runs against the real SQLite journal with adapters that implement the
public ``RightsAdapter`` protocol, so each component's outcome is chosen by the test.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from fluctara.privacy.rights import (
    AdapterResult,
    ArtifactRehydrationError,
    ComponentStatus,
    RightsCoordinator,
    RightsJobStore,
    RightsOperation,
    validate_receipt,
)
from tests.unit.privacy_rights_support import (
    ScriptedAdapter,
    adapter_for,
    execute_sql,
    open_store,
    scripted_adapters,
)

_EXPORT = AdapterResult(
    ComponentStatus.COMPLETED, "scripted.exported", 1, artifact={"rows": [{"locale": "sk"}]}
)


def _completed_receipt(store: RightsJobStore) -> dict[str, Any]:
    """Run an access job to completion and return its receipt."""
    coordinator = RightsCoordinator(store, scripted_adapters())
    job = coordinator.create_job("subject-a", RightsOperation.ACCESS, "access-receipt")
    outcome = coordinator.run_job("subject-a", job["job_id"])
    assert outcome is not None
    return outcome.receipt


def test_two_adapters_for_one_component_are_refused(tmp_path: Path) -> None:
    """Each manifest component has exactly one adapter."""
    store = open_store(tmp_path / "rights.db")
    adapters = scripted_adapters()
    with pytest.raises(RuntimeError, match="duplicate rights adapter component"):
        RightsCoordinator(store, [*adapters, ScriptedAdapter(adapters[0].component_id)])
    store.close()


def test_running_another_subjects_job_returns_nothing(tmp_path: Path) -> None:
    """A foreign job is indistinguishable from an absent one and nothing executes."""
    store = open_store(tmp_path / "rights.db")
    adapters = scripted_adapters()
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("subject-a", RightsOperation.ERASURE, "erase-1")
    assert coordinator.run_job("subject-b", job["job_id"]) is None
    assert sum(adapter.calls for adapter in adapters) == 0
    store.close()


def test_running_a_job_leased_by_another_worker_returns_nothing(tmp_path: Path) -> None:
    """While another worker holds a live lease, the coordinator does not touch the job."""
    store = open_store(tmp_path / "rights.db")
    adapters = scripted_adapters()
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("subject-a", RightsOperation.ERASURE, "erase-1")
    assert store.acquire_lease("subject-a", job["job_id"], lease_seconds=300) is not None
    assert coordinator.run_job("subject-a", job["job_id"]) is None
    assert sum(adapter.calls for adapter in adapters) == 0
    store.close()


def test_retry_of_a_partial_export_returns_the_artifacts_of_earlier_components(
    tmp_path: Path,
) -> None:
    """A retry re-delivers the export that already succeeded, verified against its digest."""
    store = open_store(tmp_path / "rights.db")
    exporter = ScriptedAdapter("CMP-ORM", _EXPORT)
    flaky = ScriptedAdapter("CMP-TELEMETRY")
    flaky.error = ConnectionError("processor unavailable")
    coordinator = RightsCoordinator(store, scripted_adapters(exporter, flaky))
    job = coordinator.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    first = coordinator.run_job("subject-a", job["job_id"])
    assert first is not None
    assert first.receipt["status"] == "partial"

    flaky.error = None
    second = coordinator.run_job("subject-a", job["job_id"])

    assert second is not None
    assert second.receipt["status"] == "completed"
    assert second.artifacts["CMP-ORM"] == {"rows": [{"locale": "sk"}]}
    assert exporter.calls == 2
    store.close()


def test_replay_fails_when_an_export_component_becomes_unavailable(tmp_path: Path) -> None:
    """A completed export is never replayed without re-reading its source component."""
    store = open_store(tmp_path / "rights.db")
    exporter = ScriptedAdapter("CMP-ORM", _EXPORT)
    coordinator = RightsCoordinator(store, scripted_adapters(exporter))
    job = coordinator.create_job("subject-a", RightsOperation.PORTABILITY, "port-1")
    assert coordinator.run_job("subject-a", job["job_id"]) is not None

    outage = ConnectionError("store unavailable")
    exporter.error = outage
    with pytest.raises(ArtifactRehydrationError, match="component unavailable: CMP-ORM") as info:
        coordinator.run_job("subject-a", job["job_id"])
    assert info.value.__cause__ is outage
    store.close()


def test_replay_fails_when_the_journal_names_a_component_the_manifest_excludes(
    tmp_path: Path,
) -> None:
    """A digest for a component that no longer supports the operation stops the replay.

    Telemetry does not take part in portability. The journal row is written as a release
    with a different manifest would have left it; the current coordinator must refuse to
    reproduce an artifact it cannot legitimately produce.
    """
    path = tmp_path / "rights.db"
    store = open_store(path)
    adapters = scripted_adapters()
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("subject-a", RightsOperation.PORTABILITY, "port-1")
    assert coordinator.run_job("subject-a", job["job_id"]) is not None
    execute_sql(
        path,
        "UPDATE rights_components SET artifact_digest=? WHERE job_id=? AND component_id=?",
        ("0" * 64, job["job_id"], "CMP-TELEMETRY"),
    )

    with pytest.raises(ArtifactRehydrationError, match="manifest no longer matches"):
        coordinator.run_job("subject-a", job["job_id"])
    assert adapter_for(adapters, "CMP-TELEMETRY").calls == 0
    store.close()


def test_receipt_with_an_unknown_schema_is_rejected(tmp_path: Path) -> None:
    """Only the declared receipt schema is accepted."""
    store = open_store(tmp_path / "rights.db")
    receipt = _completed_receipt(store)
    receipt["schema_version"] = "fluctara.rights.receipt.v0"
    with pytest.raises(ValueError, match="unknown rights receipt schema"):
        validate_receipt(receipt)
    store.close()


def test_receipt_missing_a_component_is_rejected(tmp_path: Path) -> None:
    """A receipt must account for every manifest component."""
    store = open_store(tmp_path / "rights.db")
    receipt = _completed_receipt(store)
    receipt["components"] = receipt["components"][:-1]
    with pytest.raises(ValueError, match="receipt component coverage mismatch"):
        validate_receipt(receipt)
    store.close()


def test_receipt_with_reordered_components_is_rejected(tmp_path: Path) -> None:
    """Components appear in manifest order so receipts compare byte for byte."""
    store = open_store(tmp_path / "rights.db")
    receipt = _completed_receipt(store)
    receipt["components"] = list(reversed(receipt["components"]))
    with pytest.raises(ValueError, match="receipt component order mismatch"):
        validate_receipt(receipt)
    store.close()


def test_receipt_with_an_unknown_component_status_is_rejected(tmp_path: Path) -> None:
    """Component states come from the closed status enumeration."""
    store = open_store(tmp_path / "rights.db")
    receipt = _completed_receipt(store)
    receipt["components"][0]["component_status"] = "skipped"
    with pytest.raises(ValueError, match="unknown receipt component status"):
        validate_receipt(receipt)
    store.close()


def test_receipt_with_a_malformed_digest_is_rejected(tmp_path: Path) -> None:
    """Artifact digests are lowercase hexadecimal SHA-256 values."""
    store = open_store(tmp_path / "rights.db")
    receipt = _completed_receipt(store)
    receipt["components"][0]["prior_artifact_digest"] = "SHA256:ABC"
    with pytest.raises(ValueError, match="invalid receipt digest field: prior_artifact_digest"):
        validate_receipt(receipt)
    store.close()


def test_receipt_component_without_an_action_code_is_accepted(tmp_path: Path) -> None:
    """A component that has not yet acted carries no action code and still validates."""
    store = open_store(tmp_path / "rights.db")
    receipt = copy.deepcopy(_completed_receipt(store))
    receipt["components"][0]["action_code"] = None
    validate_receipt(receipt)
    store.close()
