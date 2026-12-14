# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Service Tests
"""Real graph, relational ledger and public service orchestration tests."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.evidence_findings import (
    EvidenceFindingCreate,
    EvidenceFindingKind,
    EvidenceFindingRevisionCreate,
    FindingLifecycleChange,
)
from fluctara.contracts.evidence_graph import EvidenceObject, EvidenceRelation
from fluctara.db.models import Base
from fluctara.evidence.graph import EvidenceGraphStore
from fluctara.evidence_findings.persistence import finding_content
from fluctara.evidence_findings.service import (
    EvidenceFindingService,
    FindingSourceIntegrityError,
    FindingSourceNotFoundError,
)
from fluctara.evidence_findings.store import EvidenceFindingStore

ROOT = Path(__file__).resolve().parents[2]
GRAPH_FIXTURE = ROOT / "tests/fixtures/evidence_graph_v1_examples.json"
FINDING_FIXTURE = ROOT / "tests/fixtures/evidence_findings_v1_examples.json"
KEY = b"service-integrity-key-material-at-least-32-bytes"


def _graph_fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(GRAPH_FIXTURE.read_text(encoding="utf-8")))


def _create_graph(store: EvidenceGraphStore, owner: str = "owner") -> dict[str, Any]:
    graph = _graph_fixture()["graph"]
    return store.create_graph(
        owner,
        "private-subject-1",
        "service-graph-1",
        graph["purpose_id"],
        [EvidenceObject.model_validate(item) for item in graph["objects"]],
        [EvidenceRelation.model_validate(item) for item in graph["relations"]],
    )


def _request(graph: dict[str, Any], **updates: object) -> EvidenceFindingCreate:
    payload = deepcopy(json.loads(FINDING_FIXTURE.read_text(encoding="utf-8"))["null_result"])
    payload["subject_ref"] = graph["graph"]["subject_ref"]
    payload["source"] = {
        "object_id": "adverse_event-1",
        "version": "v1",
        "source_type": "evidence_graph_object",
        "sha256": f"sha256:{'a' * 64}",
    }
    payload["evidence_graph"] = {
        "graph_id": graph["graph"]["graph_id"],
        "revision": graph["graph"]["revision"],
        "sha256": graph["revision_digest"],
    }
    payload.update(updates)
    return EvidenceFindingCreate.model_validate(payload)


@pytest.fixture
def service(tmp_path: Path) -> Iterator[tuple[EvidenceFindingService, EvidenceGraphStore]]:
    """Provide real isolated SQLite graph and relational authorities."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    graphs = EvidenceGraphStore(tmp_path / "graphs.db", integrity_key=KEY)
    with factory() as db:
        yield (
            EvidenceFindingService(
                EvidenceFindingStore(db, integrity_key=KEY),
                graphs,
                minimum_distinct_subjects=5,
            ),
            graphs,
        )
    graphs.close()
    engine.dispose()


def test_real_source_lifecycle_queries_and_reports(
    service: tuple[EvidenceFindingService, EvidenceGraphStore],
) -> None:
    """A real source crosses create, correction, reports and both tombstones."""
    findings, graphs = service
    graph = _create_graph(graphs)
    request = _request(graph)
    first = findings.create("owner", "operator", request)
    assert findings.create("owner", "operator", request) == first

    payload = finding_content(first).model_dump(mode="python")
    payload["observation"] = first.observation.model_copy(update={"reason_code": "reviewed"})
    payload.update(
        expected_revision=1,
        expected_sha256=first.finding_sha256,
        correction_reason="source_reviewed",
    )
    corrected = findings.revise(
        "owner",
        "reviewer",
        first.finding_id,
        EvidenceFindingRevisionCreate.model_validate(payload),
    )

    assert findings.get("owner", first.finding_id) == corrected
    assert findings.history("owner", first.finding_id) == (first, corrected)
    assert findings.list_current("owner") == (corrected,)
    assert findings.impact("owner", "claim.1").finding_ids == (first.finding_id,)
    assert findings.impact("owner", "absent").finding_ids == ()
    assert findings.aggregate("owner").suppressed is True
    assert findings.verify("owner", first.finding_id).verified_revisions == 2
    assert findings.export("owner", first.finding_id).history == (first, corrected)

    withdrawn = findings.withdraw(
        "owner",
        "operator",
        first.finding_id,
        FindingLifecycleChange(
            expected_revision=2,
            expected_sha256=corrected.finding_sha256,
            reason_code="owner_withdrawal",
        ),
    )
    second = findings.create(
        "owner",
        "operator",
        _request(graph, finding_id="finding.rights", idempotency_key="request.rights"),
    )
    pseudonymised = findings.pseudonymise(
        "owner",
        "operator",
        second.finding_id,
        FindingLifecycleChange(
            expected_revision=1,
            expected_sha256=second.finding_sha256,
            reason_code="rights_request",
        ),
    )
    assert withdrawn.lifecycle.value == "withdrawn"
    assert pseudonymised.lifecycle.value == "pseudonymised_by_rights_request"


def test_source_and_contradiction_boundaries_fail_closed(
    service: tuple[EvidenceFindingService, EvidenceGraphStore],
) -> None:
    """Owner, exact revision, source presence and contradiction references are enforced."""
    findings, graphs = service
    graph = _create_graph(graphs)
    valid = _request(graph)
    first = findings.create("owner", "operator", valid)

    invalid_requests = (
        valid.model_copy(
            update={
                "evidence_graph": valid.evidence_graph.model_copy(update={"graph_id": "absent"})
            }
        ),
        valid.model_copy(
            update={"evidence_graph": valid.evidence_graph.model_copy(update={"revision": 2})}
        ),
        valid.model_copy(update={"subject_ref": "subject:" + "f" * 32}),
        valid.model_copy(
            update={"source": valid.source.model_copy(update={"object_id": "measure-1"})}
        ),
        valid.model_copy(
            update={"source": valid.source.model_copy(update={"object_id": "absent"})}
        ),
    )
    for request in invalid_requests:
        with pytest.raises(FindingSourceNotFoundError):
            findings.create("owner", "operator", request)
    with pytest.raises(FindingSourceNotFoundError, match="source not found"):
        findings.create("other-owner", "operator", valid)

    contradiction = valid.model_copy(
        update={
            "finding_id": "finding.contradiction",
            "idempotency_key": "request.contradiction",
            "kind": EvidenceFindingKind.CONTRADICTORY_REPLICATION,
            "contradicts_finding_id": first.finding_id,
        }
    )
    assert (
        findings.create("owner", "operator", contradiction).contradicts_finding_id
        == first.finding_id
    )
    with pytest.raises(FindingSourceNotFoundError, match="cannot contradict itself"):
        findings.create(
            "owner",
            "operator",
            contradiction.model_copy(update={"contradicts_finding_id": contradiction.finding_id}),
        )
    with pytest.raises(FindingSourceNotFoundError, match="contradicted finding not found"):
        findings.create(
            "owner",
            "operator",
            contradiction.model_copy(
                update={
                    "finding_id": "finding.missing-target",
                    "idempotency_key": "request.missing-target",
                    "contradicts_finding_id": "finding.absent",
                }
            ),
        )

    with closing(sqlite3.connect(graphs.path)) as conn, conn:
        conn.execute(
            "UPDATE evidence_graph_revisions SET revision_json='{}' WHERE graph_id=?",
            (graph["graph"]["graph_id"],),
        )
        conn.commit()
    with pytest.raises(FindingSourceIntegrityError, match="integrity unavailable"):
        findings.create("owner", "operator", valid)


class _InvalidGraphStore(EvidenceGraphStore):
    """Public-store boundary variant returning an invalid decoded payload."""

    def get_graph(self, owner_id: str, graph_id: str) -> dict[str, Any] | None:
        del owner_id, graph_id
        return {"graph": "invalid"}


class _InvalidObjectGraphStore(EvidenceGraphStore):
    """Decoded graph containing invalid and explicitly missing source objects."""

    def get_graph(self, owner_id: str, graph_id: str) -> dict[str, Any] | None:
        del owner_id
        return {
            "revision_digest": f"sha256:{'b' * 64}",
            "graph": {
                "graph_id": graph_id,
                "revision": 1,
                "subject_ref": "subject:" + "1" * 32,
                "objects": [
                    None,
                    {
                        "object_id": "adverse_event-1",
                        "version": "v1",
                        "digest": f"sha256:{'a' * 64}",
                        "state": "missing",
                    },
                ],
            },
        }


def test_invalid_decoded_graph_and_configuration_are_rejected(tmp_path: Path) -> None:
    """Defensive decoded-payload and aggregation configuration checks fail closed."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    graphs = _InvalidGraphStore(tmp_path / "invalid.db", integrity_key=KEY)
    with Session(engine) as db:
        store = EvidenceFindingStore(db, integrity_key=KEY)
        for minimum in (4, 101):
            with pytest.raises(ValueError, match="between 5 and 100"):
                EvidenceFindingService(store, graphs, minimum_distinct_subjects=minimum)
        findings = EvidenceFindingService(store, graphs, minimum_distinct_subjects=5)
        graph = {
            "graph": {
                "subject_ref": "subject:" + "1" * 32,
                "graph_id": "graph.invalid",
                "revision": 1,
            },
            "revision_digest": f"sha256:{'b' * 64}",
        }
        with pytest.raises(FindingSourceIntegrityError, match="payload is invalid"):
            findings.create("owner", "operator", _request(graph))
    graphs.close()

    invalid_objects = _InvalidObjectGraphStore(tmp_path / "objects.db", integrity_key=KEY)
    with Session(engine) as db:
        findings = EvidenceFindingService(
            EvidenceFindingStore(db, integrity_key=KEY),
            invalid_objects,
            minimum_distinct_subjects=5,
        )
        graph = {
            "graph": {
                "subject_ref": "subject:" + "1" * 32,
                "graph_id": "graph.invalid-objects",
                "revision": 1,
            },
            "revision_digest": f"sha256:{'b' * 64}",
        }
        with pytest.raises(FindingSourceNotFoundError, match="source object not found"):
            findings.create("owner", "operator", _request(graph))
    invalid_objects.close()
    engine.dispose()
