# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Graph Store Tests
"""Restart, subprocess, correction, privacy, query, concurrency, and tamper proof."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.contracts.evidence_graph import (
    EvidenceObject,
    EvidenceObjectKind,
    EvidenceObjectState,
    EvidenceRelation,
    EvidenceRelationType,
)
from fluctara.evidence.graph import (
    EvidenceGraphStore,
    EvidenceIdempotencyConflict,
    EvidenceIntegrityError,
    EvidenceRevisionConflict,
    derive_evidence_graph_integrity_key,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "tests/fixtures/evidence_graph_v1_examples.json"


def _fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))


def _objects() -> list[EvidenceObject]:
    return [EvidenceObject.model_validate(item) for item in _fixture()["graph"]["objects"]]


def _relations() -> list[EvidenceRelation]:
    return [EvidenceRelation.model_validate(item) for item in _fixture()["graph"]["relations"]]


def _create(
    store: EvidenceGraphStore,
    owner: str = "owner",
    subject: str = "private-subject-1",
    idempotency: str = "graph-request-1",
) -> dict[str, Any]:
    return store.create_graph(
        owner,
        subject,
        idempotency,
        "self-regulation-session",
        _objects(),
        _relations(),
    )


def _corrected_objects() -> list[EvidenceObject]:
    objects = _objects()
    measure = objects[7].model_copy(
        update={
            "state": EvidenceObjectState.PRESENT,
            "digest": f"sha256:{'d' * 64}",
        }
    )
    return [*objects[:7], measure, *objects[8:]]


def test_integrity_key_policy_and_in_memory_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production key policy and shared in-memory lifecycle fail closed."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="must be explicit"):
        derive_evidence_graph_integrity_key()
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        derive_evidence_graph_integrity_key("short")
    assert len(derive_evidence_graph_integrity_key("k" * 32)) == 32

    monkeypatch.setenv("FLUCTARA_PRIVACY_HMAC_KEY", "k" * 32)
    assert derive_evidence_graph_integrity_key() == derive_evidence_graph_integrity_key("k" * 32)
    monkeypatch.delenv("FLUCTARA_PRIVACY_HMAC_KEY")
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "false")
    assert len(derive_evidence_graph_integrity_key()) == 32
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        EvidenceGraphStore(":memory:", integrity_key=b"short")

    store = EvidenceGraphStore(":memory:", integrity_key=b"k" * 32)
    first = _create(store)
    second = _create(store, idempotency="graph-request-2")
    assert first["graph"]["subject_ref"] == second["graph"]["subject_ref"]
    with pytest.raises(ValueError):
        store.create_graph(
            "owner",
            "subject",
            "invalid-purpose-request",
            "",
            _objects(),
            _relations(),
        )
    assert _create(store, idempotency="graph-request-3")["graph"]["revision"] == 1
    store.close()
    store.close()


@pytest.mark.parametrize("value", ["", "control\x00value", "x" * 257])
def test_private_identifiers_are_bounded(tmp_path: Path, value: str) -> None:
    """Private lookup inputs reject empty, control, and oversized text."""
    store = EvidenceGraphStore(tmp_path / "evidence.db")
    with pytest.raises(ValueError, match="subject_id"):
        _create(store, subject=value)


def test_absent_correction_missing_revision_and_invalid_limit_fail_closed(
    tmp_path: Path,
) -> None:
    """Absent heads, missing current rows, and invalid scans do not mutate."""
    path = tmp_path / "evidence.db"
    store = EvidenceGraphStore(path)
    assert (
        store.correct_graph(
            "owner",
            "absent",
            1,
            "correction",
            _objects(),
            _relations(),
        )
        is None
    )
    for limit in (0, 201):
        with pytest.raises(ValueError, match="between 1 and 200"):
            store.query_graphs("owner", limit=limit)

    graph_id = _create(store)["graph"]["graph_id"]
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "DELETE FROM evidence_graph_revisions WHERE graph_id=?",
            (graph_id,),
        )
    with pytest.raises(EvidenceIntegrityError, match="revision is missing"):
        store.correct_graph(
            "owner",
            graph_id,
            1,
            "correction",
            _corrected_objects(),
            _relations(),
        )


def test_graph_creation_rolls_back_when_the_head_disappears(tmp_path: Path) -> None:
    """A rejected creation leaves no subject mapping and can be retried."""
    vanish_create_path = tmp_path / "vanish_create.db"
    vanish_create_store = EvidenceGraphStore(vanish_create_path)
    with closing(sqlite3.connect(vanish_create_path)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER drop_created_head "
            "AFTER INSERT ON evidence_graph_revisions "
            "BEGIN "
            "DELETE FROM evidence_graph_revisions WHERE graph_id = NEW.graph_id; "
            "DELETE FROM evidence_graph_heads WHERE graph_id = NEW.graph_id; "
            "END"
        )
    with pytest.raises(EvidenceIntegrityError, match="created evidence graph head disappeared"):
        _create(vanish_create_store)

    with closing(sqlite3.connect(vanish_create_path)) as conn, conn:
        assert conn.execute("SELECT count(*) FROM evidence_subject_mappings").fetchone() == (0,)
        conn.execute("DROP TRIGGER drop_created_head")
    assert _create(vanish_create_store)["graph"]["revision"] == 1


def test_graph_correction_rolls_back_when_the_head_disappears(tmp_path: Path) -> None:
    """A failed write leaves the previous graph intact for a clean retry."""
    vanish_correct_path = tmp_path / "vanish_correct.db"
    vanish_correct_store = EvidenceGraphStore(vanish_correct_path)
    vanish_id = _create(vanish_correct_store)["graph"]["graph_id"]
    with closing(sqlite3.connect(vanish_correct_path)) as conn, conn:
        conn.execute(
            "CREATE TRIGGER drop_corrected_head "
            "AFTER UPDATE ON evidence_graph_heads "
            "BEGIN "
            "DELETE FROM evidence_graph_revisions WHERE graph_id = NEW.graph_id; "
            "DELETE FROM evidence_graph_heads WHERE graph_id = NEW.graph_id; "
            "END"
        )
    with pytest.raises(EvidenceIntegrityError, match="corrected evidence graph head disappeared"):
        vanish_correct_store.correct_graph(
            "owner",
            vanish_id,
            1,
            "correction",
            _corrected_objects(),
            _relations(),
        )

    restored = vanish_correct_store.get_graph("owner", vanish_id)
    assert restored is not None
    assert restored["graph"]["revision"] == 1
    with closing(sqlite3.connect(vanish_correct_path)) as conn, conn:
        conn.execute("DROP TRIGGER drop_corrected_head")
    retry = vanish_correct_store.correct_graph(
        "owner", vanish_id, 1, "correction", _corrected_objects(), _relations()
    )
    assert retry is not None and retry["graph"]["revision"] == 2


@pytest.mark.parametrize("damage", ["header", "payload", "metadata"])
def test_correction_refuses_inconsistent_storage_without_appending(
    tmp_path: Path, damage: str
) -> None:
    """A rejected correction preserves the exact stored head and revision rows."""
    path = tmp_path / "evidence.db"
    store = EvidenceGraphStore(path)
    graph_id = _create(store)["graph"]["graph_id"]
    with closing(sqlite3.connect(path)) as conn:
        with conn:
            if damage == "header":
                conn.execute("UPDATE evidence_graph_heads SET updated_at='incomplete'")
            elif damage == "payload":
                conn.execute("UPDATE evidence_graph_revisions SET revision_json='{}'")
            else:
                conn.execute("UPDATE evidence_graph_revisions SET recorded_at='incomplete'")

        head = conn.execute("SELECT * FROM evidence_graph_heads").fetchall()
        revisions = conn.execute("SELECT * FROM evidence_graph_revisions").fetchall()
        with pytest.raises(EvidenceIntegrityError):
            store.correct_graph(
                "owner", graph_id, 1, "correction", _corrected_objects(), _relations()
            )
        assert conn.execute("SELECT * FROM evidence_graph_heads").fetchall() == head
        assert conn.execute("SELECT * FROM evidence_graph_revisions").fetchall() == revisions


def test_query_filters_and_result_limit(tmp_path: Path) -> None:
    """Exact provenance filters skip mismatches and stop at the requested bound."""
    store = EvidenceGraphStore(tmp_path / "evidence.db")
    profile = _objects()[0]
    first = store.create_graph(
        "owner",
        "subject-1",
        "request-1",
        "purpose",
        [profile],
        [],
    )
    store.create_graph(
        "owner",
        "subject-2",
        "request-2",
        "purpose",
        [profile],
        [],
    )
    assert len(store.query_graphs("owner", limit=1)) == 1
    assert store.query_graphs("owner", object_kind=EvidenceObjectKind.OUTCOME) == []
    assert store.query_graphs("owner", object_id="absent") == []
    assert store.query_graphs("owner", object_state=EvidenceObjectState.MISSING) == []
    assert (
        store.query_graphs(
            "owner",
            relation_type=EvidenceRelationType.SUPPORTS_CLAIM,
        )
        == []
    )
    assert first["graph"]["subject_ref"] != ""


def test_graph_scan_limit_is_per_owner_and_precedes_filtering() -> None:
    """Even a one-result request must reject an oversized owner scan."""
    store = EvidenceGraphStore(":memory:")
    profile = _objects()[0]
    try:
        store.create_graph("other", "subject", "request", "purpose", [profile], [])
        for index in range(10_000):
            store.create_graph("owner", "subject", f"request-{index}", "purpose", [profile], [])
        assert len(store.query_graphs("owner", limit=1)) == 1
        store.create_graph("owner", "subject", "overflow", "purpose", [profile], [])
        with pytest.raises(ValueError, match="scan exceeds"):
            store.query_graphs("owner", limit=1, object_id="absent")
        assert len(store.query_graphs("other", limit=1)) == 1
    finally:
        store.close()


def test_graph_survives_restart_and_never_stores_raw_subject(tmp_path: Path) -> None:
    """File-backed history survives while raw subject identity stays absent."""
    path = tmp_path / "evidence.db"
    first = EvidenceGraphStore(path)
    created = _create(first)
    graph_id = created["graph"]["graph_id"]
    first.close()

    reopened = EvidenceGraphStore(path)
    loaded = reopened.get_graph("owner", graph_id)
    assert loaded is not None
    assert loaded["graph"]["subject_ref"].startswith("subject:")
    assert loaded["summary"]["missing_object_ids"] == ["measure-1"]
    integrity = reopened.verify_integrity("owner", graph_id)
    assert integrity is not None and integrity.valid is True
    assert b"private-subject-1" not in path.read_bytes()


def test_real_subprocess_correction_is_visible_after_restart(tmp_path: Path) -> None:
    """A fresh Python process appends an exact correction to the same authority."""
    path = tmp_path / "evidence.db"
    store = EvidenceGraphStore(path)
    graph_id = _create(store)["graph"]["graph_id"]
    store.close()
    payload = json.dumps(
        {
            "objects": [item.model_dump(mode="json") for item in _corrected_objects()],
            "relations": [item.model_dump(mode="json") for item in _relations()],
        },
        separators=(",", ":"),
    )
    code = (
        "import json,sys;"
        "from fluctara.contracts.evidence_graph import EvidenceObject,EvidenceRelation;"
        "from fluctara.evidence.graph import EvidenceGraphStore;"
        "p=json.loads(sys.argv[3]);s=EvidenceGraphStore(sys.argv[1]);"
        "r=s.correct_graph('owner',sys.argv[2],1,'measure-recovered',"
        "[EvidenceObject.model_validate(x) for x in p['objects']],"
        "[EvidenceRelation.model_validate(x) for x in p['relations']]);"
        "assert r and r['graph']['revision']==2"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    subprocess.run(
        [sys.executable, "-c", code, str(path), graph_id, payload],
        check=True,
        env=env,
    )

    reopened = EvidenceGraphStore(path)
    loaded = reopened.get_graph("owner", graph_id)
    assert loaded is not None
    assert loaded["graph"]["revision"] == 2
    assert loaded["summary"]["missing_object_ids"] == []


def test_owner_scope_idempotency_and_exact_correction_fail_closed(tmp_path: Path) -> None:
    """Foreign IDs and stale or empty corrections reveal no mutable path."""
    store = EvidenceGraphStore(tmp_path / "evidence.db")
    created = _create(store)
    graph_id = created["graph"]["graph_id"]
    assert _create(store)["graph"]["graph_id"] == graph_id
    assert store.get_graph("attacker", graph_id) is None
    assert store.verify_integrity("attacker", graph_id) is None
    assert store.list_history("attacker", graph_id) is None
    assert store.export_graph("attacker", graph_id) is None
    with pytest.raises(EvidenceIdempotencyConflict):
        _create(store, subject="different-private-subject")
    with pytest.raises(EvidenceRevisionConflict, match="must change"):
        store.correct_graph(
            "owner",
            graph_id,
            1,
            "no-change",
            _objects(),
            _relations(),
        )
    corrected = store.correct_graph(
        "owner",
        graph_id,
        1,
        "measure-recovered",
        _corrected_objects(),
        _relations(),
    )
    assert corrected is not None and corrected["graph"]["revision"] == 2
    with pytest.raises(EvidenceRevisionConflict, match="current revision is 2"):
        store.correct_graph(
            "owner",
            graph_id,
            1,
            "stale-writer",
            _objects(),
            _relations(),
        )


def test_history_export_query_and_pseudonymisation_preserve_boundaries(
    tmp_path: Path,
) -> None:
    """Queries retain nulls while mapping deletion prevents subject relinking."""
    path = tmp_path / "evidence.db"
    store = EvidenceGraphStore(path)
    created = _create(store)
    graph_id = created["graph"]["graph_id"]
    old_subject_ref = created["graph"]["subject_ref"]
    store.correct_graph(
        "owner",
        graph_id,
        1,
        "measure-recovered",
        _corrected_objects(),
        _relations(),
    )
    history = store.list_history("owner", graph_id)
    assert history is not None and [item["graph"]["revision"] for item in history] == [1, 2]
    exported = store.export_graph("owner", graph_id)
    assert exported is not None
    assert exported["subject_identity_included"] is False
    assert "private-subject-1" not in json.dumps(exported)
    assert (
        len(
            store.query_graphs(
                "owner",
                object_kind=EvidenceObjectKind.CLAIM_STATE,
                relation_type=EvidenceRelationType.CONTRADICTS_CLAIM,
            )
        )
        == 1
    )
    assert (
        store.query_graphs(
            "owner",
            object_state=EvidenceObjectState.MISSING,
        )
        == []
    )
    deletion = store.pseudonymise_subject("owner", "private-subject-1")
    assert deletion == {"mapping_deleted": True, "retained_graphs": 1}
    assert store.pseudonymise_subject("owner", "private-subject-1") == {
        "mapping_deleted": False,
        "retained_graphs": 0,
    }
    replacement = _create(store, idempotency="graph-request-2")
    assert replacement["graph"]["subject_ref"] != old_subject_ref
    assert b"private-subject-1" not in path.read_bytes()


def test_concurrent_corrections_accept_exactly_one_writer(tmp_path: Path) -> None:
    """Two writers targeting one revision cannot both append."""
    store = EvidenceGraphStore(tmp_path / "evidence.db")
    graph_id = _create(store)["graph"]["graph_id"]
    outcomes: list[str] = []

    def write(reason: str) -> None:
        try:
            store.correct_graph(
                "owner",
                graph_id,
                1,
                reason,
                _corrected_objects(),
                _relations(),
            )
            outcomes.append("created")
        except EvidenceRevisionConflict:
            outcomes.append("conflict")

    first = threading.Thread(target=write, args=("writer-one",))
    second = threading.Thread(target=write, args=("writer-two",))
    first.start()
    second.start()
    first.join()
    second.join()
    assert sorted(outcomes) == ["conflict", "created"]


def test_head_owner_tampering_cannot_reassign_graph(tmp_path: Path) -> None:
    """Authenticated owner metadata prevents storage-level graph reassignment."""
    path = tmp_path / "evidence.db"
    store = EvidenceGraphStore(path)
    graph_id = _create(store)["graph"]["graph_id"]
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "UPDATE evidence_graph_heads SET owner_id='attacker' WHERE graph_id=?",
            (graph_id,),
        )
    assert store.verify_integrity("owner", graph_id) is None
    integrity = store.verify_integrity("attacker", graph_id)
    assert integrity is not None and integrity.valid is False
    with pytest.raises(EvidenceIntegrityError):
        store.get_graph("attacker", graph_id)


@pytest.mark.parametrize(
    "tamper",
    [
        "head",
        "head-key",
        "mutate",
        "digest",
        "revision-key",
        "revision-mac",
        "insert",
        "reorder",
        "delete",
        "truncate",
    ],
)
def test_revision_and_head_tampering_is_detected(tmp_path: Path, tamper: str) -> None:
    """Header, revision-chain, order, deletion and truncation attacks fail closed."""
    path = tmp_path / "evidence.db"
    store = EvidenceGraphStore(path)
    graph_id = _create(store)["graph"]["graph_id"]
    store.correct_graph(
        "owner",
        graph_id,
        1,
        "measure-recovered",
        _corrected_objects(),
        _relations(),
    )
    with closing(sqlite3.connect(path)) as conn, conn:
        if tamper == "head":
            conn.execute(
                "UPDATE evidence_graph_heads SET head_digest=? WHERE graph_id=?",
                (f"sha256:{'0' * 64}", graph_id),
            )
        elif tamper == "head-key":
            conn.execute(
                "UPDATE evidence_graph_heads SET integrity_key_id='foreign' WHERE graph_id=?",
                (graph_id,),
            )
        elif tamper == "mutate":
            conn.execute(
                """
                UPDATE evidence_graph_revisions SET revision_json='{}'
                WHERE graph_id=? AND revision=1
                """,
                (graph_id,),
            )
        elif tamper == "digest":
            conn.execute(
                """
                UPDATE evidence_graph_revisions SET revision_digest=?
                WHERE graph_id=? AND revision=1
                """,
                (f"sha256:{'0' * 64}", graph_id),
            )
        elif tamper == "revision-key":
            conn.execute(
                """
                UPDATE evidence_graph_revisions SET integrity_key_id='foreign'
                WHERE graph_id=? AND revision=1
                """,
                (graph_id,),
            )
        elif tamper == "revision-mac":
            conn.execute(
                """
                UPDATE evidence_graph_revisions SET revision_mac='invalid'
                WHERE graph_id=? AND revision=1
                """,
                (graph_id,),
            )
        elif tamper == "insert":
            conn.execute(
                """
                INSERT INTO evidence_graph_revisions(
                    graph_id, revision, revision_json, revision_digest,
                    previous_digest, previous_mac, revision_mac, integrity_key_id,
                    recorded_at
                )
                SELECT graph_id, 3, revision_json, revision_digest,
                       previous_digest, previous_mac, revision_mac, integrity_key_id,
                       recorded_at
                FROM evidence_graph_revisions WHERE graph_id=? AND revision=2
                """,
                (graph_id,),
            )
        elif tamper == "reorder":
            conn.execute(
                """
                UPDATE evidence_graph_revisions SET revision=revision+10
                WHERE graph_id=?
                """,
                (graph_id,),
            )
            conn.execute(
                """
                UPDATE evidence_graph_revisions SET revision=13-revision
                WHERE graph_id=?
                """,
                (graph_id,),
            )
        elif tamper == "delete":
            conn.execute(
                "DELETE FROM evidence_graph_revisions WHERE graph_id=? AND revision=1",
                (graph_id,),
            )
        else:
            conn.execute(
                "DELETE FROM evidence_graph_revisions WHERE graph_id=? AND revision=2",
                (graph_id,),
            )
    integrity = store.verify_integrity("owner", graph_id)
    assert integrity is not None and integrity.valid is False
    with pytest.raises(EvidenceIntegrityError):
        store.get_graph("owner", graph_id)


def test_comparison_sources_validates_snapshot_and_revision_order(tmp_path: Path) -> None:
    """Comparison snapshots return None for absent graphs, reject stale heads and bad ranges."""
    store = EvidenceGraphStore(tmp_path / "evidence.db")
    try:
        assert store.comparison_sources("owner", "absent", 1, 2, 2) is None

        created = _create(store)
        graph_id = created["graph"]["graph_id"]
        corrected = store.correct_graph(
            "owner",
            graph_id,
            1,
            "measure-recovered",
            _corrected_objects(),
            _relations(),
        )
        assert corrected is not None and corrected["graph"]["revision"] == 2

        with pytest.raises(EvidenceRevisionConflict, match="revision changed"):
            store.comparison_sources("owner", graph_id, 1, 2, 1)

        for base_rev, target_rev in ((0, 2), (2, 2), (2, 1), (1, 3)):
            with pytest.raises(ValueError, match="ascending and at or below current"):
                store.comparison_sources("owner", graph_id, base_rev, target_rev, 2)

        snapshot = store.comparison_sources("owner", graph_id, 1, 2, 2)
        assert snapshot is not None
        base_doc, target_doc, current_doc = snapshot
        assert base_doc["graph"]["revision"] == 1
        assert target_doc["graph"]["revision"] == 2
        assert current_doc["graph"]["revision"] == 2
    finally:
        store.close()
