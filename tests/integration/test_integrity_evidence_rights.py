# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integrity Evidence Rights Component Tests
"""``CMP-INTEGRITY`` exports the evidence stores and retains them on account erasure.

Delivery receipts, evidence graphs and claims are created through their real routes; the
adapter is the one ``build_default_adapters`` uses, over the process's stores.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.claims import (
    existing_claim_lifecycle_store,
    get_claim_lifecycle_store,
    reset_claim_lifecycle_store,
)
from fluctara.api.v1.delivery import (
    existing_delivery_store,
    get_delivery_store,
    reset_delivery_store,
)
from fluctara.api.v1.evidence_graph import (
    existing_evidence_graph_store,
    get_evidence_graph_store,
    reset_evidence_graph_store,
)
from fluctara.evidence.delivery import DeliveryIntegrityError
from fluctara.evidence.graph import EvidenceIntegrityError
from fluctara.platform.auth import create_token
from fluctara.privacy.integrity_adapter import build_integrity_adapter
from fluctara.privacy.registry import (
    COMPONENT_BY_ID,
    MANIFEST_VERSION,
    RETENTION_PROFILES,
    generate_privacy_copy,
)
from fluctara.privacy.rights import ComponentStatus, RightsOperation
from fluctara.server import _AUTH_SECRET, create_app
from tests.evidence_rights_support import seed_evidence

STORE_FILES = ("delivery.db", "evidence-graph.db", "claim-lifecycle.db")
EMPTY: dict[str, list[Any]] = {
    "delivery_receipts": [],
    "evidence_graphs": [],
    "claim_lifecycles": [],
}


def _reset_stores() -> None:
    reset_delivery_store()
    reset_evidence_graph_store()
    reset_claim_lifecycle_store()


@pytest.fixture
def evidence_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """A real app whose three evidence stores default to files in ``tmp_path``."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    for name in (
        "FLUCTARA_DELIVERY_DB_PATH",
        "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
        "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    _reset_stores()
    try:
        yield create_app()
    finally:
        _reset_stores()


def _client(app: Any, owner: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(owner, _AUTH_SECRET)}"
    return client


def _as_json(value: Any) -> Any:
    return json.loads(json.dumps(value))


def test_the_manifest_lists_the_evidence_stores_under_cmp_integrity() -> None:
    """The component, its three families and operations, and the unapproved profile."""
    component = COMPONENT_BY_ID["CMP-INTEGRITY"]
    assert component.adapter == "IntegrityEvidenceRightsAdapter"
    assert component.families == (
        "delivery_receipts_and_events",
        "evidence_graph_heads_revisions_subject_mappings",
        "claim_lifecycle_heads_revisions",
    )
    assert component.operations == frozenset({"access", "portability", "erasure"})
    # CMP-INTEGRITY arrived in manifest 2026-11-24.4; later manifests keep it.
    assert tuple(int(part) for part in MANIFEST_VERSION.replace(".", "-").split("-")) >= (
        2026,
        11,
        24,
        4,
    )
    assert RETENTION_PROFILES["RET-INTEGRITY"].approved is False
    listed = {row["id"]: row for row in generate_privacy_copy()["data_components"]}
    assert listed["CMP-INTEGRITY"]["owner"] == "CTX-EVIDENCE"


def test_export_holds_the_subjects_records_as_their_routes_show_them(evidence_app: Any) -> None:
    """Access and portability export the subject's receipt, graph and claim, nobody else's."""
    alice, bob = _client(evidence_app, "alice"), _client(evidence_app, "bob")
    mine = seed_evidence(alice, "alice")
    theirs = seed_evidence(bob, "bob")
    adapter = build_integrity_adapter()

    access = adapter.process(RightsOperation.ACCESS, "alice", "job-a")
    assert (access.status, access.action_code, access.record_count) == (
        ComponentStatus.COMPLETED,
        "integrity.exported",
        3,
    )
    artifact = _as_json(access.artifact)
    receipt = alice.get(f"/api/v1/delivery/receipts/{mine['receipt_id']}").json()
    graph = alice.get(f"/api/v1/evidence-graphs/{mine['graph_id']}/export").json()
    history = alice.get(f"/api/v1/claims/{mine['claim_id']}/history").json()
    assert artifact == {
        "delivery_receipts": [receipt],
        "evidence_graphs": [graph],
        "claim_lifecycles": [history],
    }
    assert not set(theirs.values()) & set(json.dumps(artifact).split('"'))

    portability = adapter.process(RightsOperation.PORTABILITY, "alice", "job-b")
    assert _as_json(portability.artifact) == artifact


def test_export_is_oldest_first_and_repeatable(evidence_app: Any) -> None:
    """Several records come oldest first, and a second export is identical."""
    alice = _client(evidence_app, "alice")
    first, second = seed_evidence(alice, "one"), seed_evidence(alice, "two")
    adapter = build_integrity_adapter()
    exported = adapter.process(RightsOperation.ACCESS, "alice", "job-a")
    artifact = cast(dict[str, list[Any]], exported.artifact)
    assert exported.record_count == 6
    receipts = artifact["delivery_receipts"]
    assert {row["receipt_id"] for row in receipts} == {first["receipt_id"], second["receipt_id"]}
    assert [row["created_at"] for row in receipts] == sorted(row["created_at"] for row in receipts)
    claims = [history[0]["claim_id"] for history in artifact["claim_lifecycles"]]
    assert set(claims) == {first["claim_id"], second["claim_id"]}
    again = adapter.process(RightsOperation.ACCESS, "alice", "job-b")
    assert _as_json(again.artifact) == _as_json(artifact)


def test_erasure_keeps_every_record_and_names_ret_integrity(evidence_app: Any) -> None:
    """Erasure answers ``retained`` with the count and leaves every record readable."""
    alice, bob = _client(evidence_app, "alice"), _client(evidence_app, "bob")
    mine = seed_evidence(alice, "alice")
    seed_evidence(bob, "bob")
    erased = build_integrity_adapter().process(RightsOperation.ERASURE, "alice", "job-a")
    assert (erased.status, erased.action_code, erased.record_count, erased.next_review_at) == (
        ComponentStatus.RETAINED,
        "integrity.retained_under_ret-integrity",
        3,
        "owner_decision_required",
    )
    assert alice.get(f"/api/v1/delivery/receipts/{mine['receipt_id']}").status_code == 200
    assert alice.get(f"/api/v1/evidence-graphs/{mine['graph_id']}/export").status_code == 200
    assert alice.get(f"/api/v1/claims/{mine['claim_id']}").status_code == 200


def test_an_approved_profile_gives_its_period_as_the_review_date(
    evidence_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once the owner approves RET-INTEGRITY, the receipt carries its period instead."""
    seed_evidence(_client(evidence_app, "alice"), "alice")
    approved = replace(
        RETENTION_PROFILES["RET-INTEGRITY"], approved=True, period="confirmed_period"
    )
    monkeypatch.setitem(RETENTION_PROFILES, "RET-INTEGRITY", approved)
    erased = build_integrity_adapter().process(RightsOperation.ERASURE, "alice", "job-a")
    assert (erased.status, erased.next_review_at) == (
        ComponentStatus.RETAINED,
        "confirmed_period",
    )


def test_a_proposed_period_is_not_the_review_date_before_approval(
    evidence_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A period written in before the owner approves the profile is not given as the date."""
    seed_evidence(_client(evidence_app, "alice"), "alice")
    proposed = replace(
        RETENTION_PROFILES["RET-INTEGRITY"], approved=False, period="proposed_period"
    )
    monkeypatch.setitem(RETENTION_PROFILES, "RET-INTEGRITY", proposed)
    erased = build_integrity_adapter().process(RightsOperation.ERASURE, "alice", "job-a")
    assert (erased.status, erased.next_review_at) == (
        ComponentStatus.RETAINED,
        "owner_decision_required",
    )


def test_no_store_is_created_when_none_was_used(evidence_app: Any, tmp_path: Path) -> None:
    """Without stores, access exports nothing, erasure has nothing, and no file appears."""
    del evidence_app
    adapter = build_integrity_adapter()
    access = adapter.process(RightsOperation.ACCESS, "alice", "job-a")
    assert (access.status, access.record_count, access.artifact) == (
        ComponentStatus.COMPLETED,
        0,
        EMPTY,
    )
    erased = adapter.process(RightsOperation.ERASURE, "alice", "job-b")
    assert (erased.status, erased.action_code, erased.record_count) == (
        ComponentStatus.COMPLETED,
        "integrity.no_subject_rows",
        0,
    )
    assert [name for name in STORE_FILES if (tmp_path / name).exists()] == []
    assert existing_delivery_store() is None
    assert existing_evidence_graph_store() is None
    assert existing_claim_lifecycle_store() is None


def test_a_subject_without_records_in_live_stores_exports_nothing(evidence_app: Any) -> None:
    """Live stores that hold only another account's records give this subject nothing."""
    seed_evidence(_client(evidence_app, "bob"), "bob")
    access = build_integrity_adapter().process(RightsOperation.ACCESS, "alice", "job-a")
    assert (access.record_count, access.artifact) == (0, EMPTY)


@pytest.mark.parametrize(
    ("existing", "get", "reset", "variable", "file_name"),
    [
        (
            existing_delivery_store,
            get_delivery_store,
            reset_delivery_store,
            "FLUCTARA_DELIVERY_DB_PATH",
            "delivery.db",
        ),
        (
            existing_evidence_graph_store,
            get_evidence_graph_store,
            reset_evidence_graph_store,
            "FLUCTARA_EVIDENCE_GRAPH_DB_PATH",
            "evidence-graph.db",
        ),
        (
            existing_claim_lifecycle_store,
            get_claim_lifecycle_store,
            reset_claim_lifecycle_store,
            "FLUCTARA_CLAIM_LIFECYCLE_DB_PATH",
            "claim-lifecycle.db",
        ),
    ],
)
def test_each_existing_getter_opens_a_live_or_stored_store_only(
    evidence_app: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    existing: Any,
    get: Any,
    reset: Any,
    variable: str,
    file_name: str,
) -> None:
    """The live store is returned; a file is opened; a live store at another path is not used."""
    del evidence_app
    live = get()
    assert existing() is live
    reset()
    assert (tmp_path / file_name).is_file()
    assert existing() is not None
    monkeypatch.setenv(variable, str(tmp_path / "elsewhere" / file_name))
    assert existing() is None
    assert not (tmp_path / "elsewhere").exists()


def test_a_graph_whose_chain_no_longer_verifies_fails_the_export(
    evidence_app: Any, tmp_path: Path
) -> None:
    """A tampered graph head raises instead of being left out of the export."""
    seed_evidence(_client(evidence_app, "alice"), "alice")
    reset_evidence_graph_store()
    with closing(sqlite3.connect(tmp_path / "evidence-graph.db")) as conn, conn:
        conn.execute(
            "UPDATE evidence_graph_heads SET head_mac = ? WHERE owner_id = ?", ("0" * 64, "alice")
        )
    with pytest.raises(EvidenceIntegrityError):
        build_integrity_adapter().process(RightsOperation.ACCESS, "alice", "job-a")


def test_a_receipt_whose_chain_no_longer_verifies_fails_the_export(
    evidence_app: Any, tmp_path: Path
) -> None:
    """A tampered delivery receipt raises too, as graphs and claims do, on both exports."""
    seed_evidence(_client(evidence_app, "alice"), "alice")
    reset_delivery_store()
    with closing(sqlite3.connect(tmp_path / "delivery.db")) as conn, conn:
        conn.execute(
            "UPDATE delivery_events SET event_json = '{}' WHERE receipt_id IN "
            "(SELECT receipt_id FROM delivery_receipts WHERE owner_id = ?)",
            ("alice",),
        )
    for operation in (RightsOperation.ACCESS, RightsOperation.PORTABILITY):
        with pytest.raises(DeliveryIntegrityError):
            build_integrity_adapter().process(operation, "alice", "job-a")
