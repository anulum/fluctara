# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Store Tests
"""Lifecycle, owner scope, replay, concurrency, restart, audit, and export tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.contracts.programme_catalogue import (
    CollectionMember,
    CollectionMembersReplace,
    ProgrammeAssetCreate,
    ProgrammeCollectionCreate,
    ProgrammeCreate,
    ProgrammeLifecycle,
    ProgrammeSkuCreate,
    ProgrammeVersionCreate,
    ProgrammeVersionTransition,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    Base,
    ProgrammeAuditRecord,
    ProgrammeCollectionRecord,
    ProgrammeCollectionRevisionRecord,
    ProgrammeIdempotencyRecord,
    ProgrammeRecord,
    ProgrammeVersionRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.programmes.store import (
    ProgrammeConflictError,
    ProgrammeNotFoundError,
    ProgrammeStore,
    ProgrammeTransitionError,
)

FIXTURE = Path("tests/fixtures/programme_catalogue_v1.json")

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


class Clock:
    def __init__(self) -> None:
        self.value = datetime(2026, 8, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        current = self.value
        self.value += timedelta(minutes=1)
        return current


@pytest.fixture()
def db() -> Iterator[Session]:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    with _Session() as session:
        yield session


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _store(db: Session, clock: Clock | None = None) -> ProgrammeStore:
    return ProgrammeStore(db, now=clock or Clock())


def _create_programme(store: ProgrammeStore, examples: dict[str, Any]) -> Any:
    return store.create_programme(
        "alice",
        "alice.operator",
        ProgrammeCreate.model_validate(examples["programme_create"]),
    )


def _create_version(
    store: ProgrammeStore,
    examples: dict[str, Any],
    *,
    key: str = "programme.version.fixture.1",
    version: str = "1.0.0",
    expected_revision: int = 1,
    supersedes_version: str | None = None,
) -> Any:
    payload = dict(examples["version_create"])
    payload.update(
        idempotency_key=key,
        version=version,
        expected_revision=expected_revision,
        supersedes_version=supersedes_version,
    )
    return store.create_version(
        "alice",
        "alice.operator",
        "programme.alpha",
        ProgrammeVersionCreate.model_validate(payload),
    )


def _activate(store: ProgrammeStore, version: str, expected_revision: int, key: str) -> Any:
    return store.transition_version(
        "alice",
        "alice.operator",
        "programme.alpha",
        version,
        ProgrammeVersionTransition(
            idempotency_key=key,
            expected_revision=expected_revision,
            target=ProgrammeLifecycle.ACTIVE,
            reason="local metadata approved",
        ),
    )


def test_version_content_is_immutable_and_lifecycle_is_append_only(
    db: Session,
    examples: dict[str, Any],
) -> None:
    store = _store(db)
    _create_programme(store, examples)
    draft = _create_version(store, examples)
    active = _activate(store, draft.version, 2, "programme.transition.fixture.1")
    withdrawn = store.transition_version(
        "alice",
        "alice.operator",
        "programme.alpha",
        draft.version,
        ProgrammeVersionTransition(
            idempotency_key="programme.transition.fixture.2",
            expected_revision=3,
            target=ProgrammeLifecycle.WITHDRAWN,
            reason="local withdrawal",
        ),
    )
    assert draft.content_sha256 == active.content_sha256 == withdrawn.content_sha256
    assert db.query(ProgrammeVersionRecord).count() == 1
    states = db.query(ProgrammeVersionStateRecord).order_by(
        ProgrammeVersionStateRecord.state_revision
    )
    assert [row.lifecycle for row in states] == ["draft", "active", "withdrawn"]
    with pytest.raises(ProgrammeTransitionError, match="not allowed"):
        store.transition_version(
            "alice",
            "alice.operator",
            "programme.alpha",
            draft.version,
            ProgrammeVersionTransition(
                idempotency_key="programme.transition.fixture.3",
                expected_revision=4,
                target=ProgrammeLifecycle.ACTIVE,
                reason="cannot restore withdrawn history",
            ),
        )


def test_idempotency_replays_across_restart_and_reuse_fails_closed(
    db: Session,
    examples: dict[str, Any],
) -> None:
    clock = Clock()
    request = ProgrammeCreate.model_validate(examples["programme_create"])
    created = _store(db, clock).create_programme("alice", "operator.one", request)
    replay = _store(db, clock).create_programme("alice", "operator.two", request)
    assert replay == created
    assert db.query(ProgrammeAuditRecord).count() == 1
    with pytest.raises(ProgrammeConflictError, match="different mutation"):
        _store(db, clock).create_programme(
            "alice",
            "operator.two",
            request.model_copy(update={"title": "Changed"}),
        )


def test_every_nested_mutation_replays_once(db: Session, examples: dict[str, Any]) -> None:
    store = _store(db)
    _create_programme(store, examples)
    version_request = ProgrammeVersionCreate.model_validate(examples["version_create"])
    version = store.create_version("alice", "alice.operator", "programme.alpha", version_request)
    assert (
        store.create_version("alice", "changed.operator", "programme.alpha", version_request)
        == version
    )
    transition_request = ProgrammeVersionTransition(
        idempotency_key="nested.transition.replay.1",
        expected_revision=2,
        target=ProgrammeLifecycle.ACTIVE,
        reason="activate",
    )
    active = store.transition_version(
        "alice", "alice.operator", "programme.alpha", "1.0.0", transition_request
    )
    assert (
        store.transition_version(
            "alice", "changed.operator", "programme.alpha", "1.0.0", transition_request
        )
        == active
    )
    asset_request = ProgrammeAssetCreate.model_validate(examples["asset_create"])
    asset = store.add_asset("alice", "alice.operator", "programme.alpha", asset_request)
    assert store.add_asset("alice", "changed.operator", "programme.alpha", asset_request) == asset
    sku_request = ProgrammeSkuCreate.model_validate(examples["sku_create"])
    sku = store.add_sku("alice", "alice.operator", "programme.alpha", sku_request)
    assert store.add_sku("alice", "changed.operator", "programme.alpha", sku_request) == sku
    collection_request = ProgrammeCollectionCreate.model_validate(examples["collection_create"])
    collection = store.create_collection("alice", "alice.operator", collection_request)
    assert store.create_collection("alice", "changed.operator", collection_request) == collection
    members_request = CollectionMembersReplace(
        idempotency_key="nested.collection.replay.1",
        expected_revision=1,
        members=(CollectionMember(position=1, programme_id="programme.alpha", version="1.0.0"),),
    )
    members = store.replace_collection_members(
        "alice", "alice.operator", collection.collection_id, members_request
    )
    assert (
        store.replace_collection_members(
            "alice", "changed.operator", collection.collection_id, members_request
        )
        == members
    )


def test_idempotency_is_scoped_to_route_target(db: Session, examples: dict[str, Any]) -> None:
    store = _store(db)
    _create_programme(store, examples)
    second = ProgrammeCreate(
        idempotency_key="programme.create.second.1",
        programme_id="programme.beta",
        slug="beta",
        title="Beta",
    )
    store.create_programme("alice", "alice.operator", second)
    first_request = ProgrammeVersionCreate.model_validate(examples["version_create"])
    store.create_version("alice", "alice.operator", "programme.alpha", first_request)
    with pytest.raises(ProgrammeConflictError, match="different mutation"):
        store.create_version("alice", "alice.operator", "programme.beta", first_request)


def test_owner_scope_and_stale_revision_are_indistinguishable_and_closed(
    db: Session,
    examples: dict[str, Any],
) -> None:
    store = _store(db)
    programme = _create_programme(store, examples)
    with pytest.raises(ProgrammeNotFoundError):
        store.get_programme("bob", programme.programme_id)
    assert store.list_programmes("bob") == ()
    request = dict(examples["version_create"])
    request["expected_revision"] = 99
    with pytest.raises(ProgrammeConflictError, match="expected revision"):
        store.create_version(
            "alice",
            "alice.operator",
            programme.programme_id,
            ProgrammeVersionCreate.model_validate(request),
        )


def test_assets_and_skus_remain_exact_version_local_metadata(
    db: Session,
    examples: dict[str, Any],
) -> None:
    store = _store(db)
    _create_programme(store, examples)
    _create_version(store, examples)
    asset_payload = dict(examples["asset_create"])
    asset_payload["expected_revision"] = 2
    asset = store.add_asset(
        "alice",
        "alice.operator",
        "programme.alpha",
        ProgrammeAssetCreate.model_validate(asset_payload),
    )
    sku_payload = dict(examples["sku_create"])
    sku_payload["expected_revision"] = 3
    sku = store.add_sku(
        "alice",
        "alice.operator",
        "programme.alpha",
        ProgrammeSkuCreate.model_validate(sku_payload),
    )
    assert asset.version == sku.version == "1.0.0"
    assert sku.local_only and not sku.provider_product_created and not sku.provider_price_created
    assert store.list_assets("alice", "programme.alpha") == (asset,)
    assert store.list_skus("alice", "programme.alpha") == (sku,)


def test_supersession_requires_active_replacement_and_preserves_history(
    db: Session,
    examples: dict[str, Any],
) -> None:
    store = _store(db)
    _create_programme(store, examples)
    first = _create_version(store, examples)
    _activate(store, first.version, 2, "activate.first.1")
    second = _create_version(
        store,
        examples,
        key="create.second.version.1",
        version="2.0.0",
        expected_revision=3,
        supersedes_version="1.0.0",
    )
    request = ProgrammeVersionTransition(
        idempotency_key="supersede.first.invalid.1",
        expected_revision=4,
        target=ProgrammeLifecycle.SUPERSEDED,
        reason="replacement prepared",
        superseded_by_version="2.0.0",
    )
    with pytest.raises(ProgrammeTransitionError, match="already be active"):
        store.transition_version("alice", "alice.operator", "programme.alpha", "1.0.0", request)
    _activate(store, second.version, 4, "activate.second.1")
    superseded = store.transition_version(
        "alice",
        "alice.operator",
        "programme.alpha",
        "1.0.0",
        request.model_copy(
            update={
                "idempotency_key": "supersede.first.valid.1",
                "expected_revision": 5,
            }
        ),
    )
    assert superseded.superseded_by_version == "2.0.0"
    assert [item.lifecycle for item in store.list_versions("alice", "programme.alpha")] == [
        ProgrammeLifecycle.SUPERSEDED,
        ProgrammeLifecycle.ACTIVE,
    ]


def test_collection_membership_is_ordered_revisioned_and_active_only(
    db: Session,
    examples: dict[str, Any],
) -> None:
    store = _store(db)
    _create_programme(store, examples)
    version = _create_version(store, examples)
    collection = store.create_collection(
        "alice",
        "alice.operator",
        ProgrammeCollectionCreate.model_validate(examples["collection_create"]),
    )
    request = CollectionMembersReplace(
        idempotency_key="collection.members.fixture.1",
        expected_revision=1,
        members=(
            CollectionMember(
                position=1,
                programme_id="programme.alpha",
                version=version.version,
            ),
        ),
    )
    with pytest.raises(ProgrammeTransitionError, match="only active"):
        store.replace_collection_members(
            "alice", "alice.operator", collection.collection_id, request
        )
    _activate(store, version.version, 2, "activate.for.collection.1")
    updated = store.replace_collection_members(
        "alice", "alice.operator", collection.collection_id, request
    )
    restarted = ProgrammeStore(db)
    assert restarted.get_collection("alice", collection.collection_id) == updated
    assert db.query(ProgrammeCollectionRevisionRecord).count() == 2


def test_audit_and_export_are_deterministic_and_detect_tampering(
    db: Session,
    examples: dict[str, Any],
) -> None:
    store = _store(db)
    _create_programme(store, examples)
    _create_version(store, examples)
    first = store.export_catalogue("alice")
    second = ProgrammeStore(db).export_catalogue("alice")
    assert first == second
    assert store.verify_audit_chain("alice")
    row = db.query(ProgrammeAuditRecord).order_by(ProgrammeAuditRecord.sequence).first()
    assert row is not None
    row.entity_id = "tampered"
    db.commit()
    assert not store.verify_audit_chain("alice")


def test_audit_predecessor_tampering_is_detected(db: Session, examples: dict[str, Any]) -> None:
    store = _store(db)
    _create_programme(store, examples)
    _create_version(store, examples)
    second = db.query(ProgrammeAuditRecord).order_by(ProgrammeAuditRecord.sequence).all()[1]
    second.previous_event_sha256 = "f" * 64
    db.commit()
    assert not store.verify_audit_chain("alice")


def test_retired_versions_reject_new_assets(db: Session, examples: dict[str, Any]) -> None:
    store = _store(db)
    _create_programme(store, examples)
    _create_version(store, examples)
    store.transition_version(
        "alice",
        "alice.operator",
        "programme.alpha",
        "1.0.0",
        ProgrammeVersionTransition(
            idempotency_key="withdraw.before.asset.1",
            expected_revision=2,
            target=ProgrammeLifecycle.WITHDRAWN,
            reason="withdraw",
        ),
    )
    request = dict(examples["asset_create"])
    with pytest.raises(ProgrammeTransitionError, match="retired"):
        store.add_asset(
            "alice",
            "alice.operator",
            "programme.alpha",
            ProgrammeAssetCreate.model_validate(request),
        )


def test_persisted_digest_and_history_corruption_fail_closed(
    db: Session,
    examples: dict[str, Any],
) -> None:
    store = _store(db)
    _create_programme(store, examples)
    _create_version(store, examples)
    version = db.query(ProgrammeVersionRecord).one()
    version.content_sha256 = "0" * 64
    db.commit()
    with pytest.raises(ProgrammeConflictError, match="version digest"):
        store.get_version("alice", "programme.alpha", "1.0.0")
    version.content_sha256 = "1" * 64
    db.query(ProgrammeVersionStateRecord).delete()
    db.commit()
    with pytest.raises(ProgrammeConflictError, match="state history"):
        store.get_version("alice", "programme.alpha", "1.0.0")


def test_collection_history_corruption_fails_closed(db: Session, examples: dict[str, Any]) -> None:
    store = _store(db)
    collection = store.create_collection(
        "alice",
        "alice.operator",
        ProgrammeCollectionCreate.model_validate(examples["collection_create"]),
    )
    revision = db.query(ProgrammeCollectionRevisionRecord).one()
    revision.members_sha256 = "0" * 64
    db.commit()
    with pytest.raises(ProgrammeConflictError, match="membership digest"):
        store.get_collection("alice", collection.collection_id)
    db.query(ProgrammeCollectionRevisionRecord).delete()
    db.commit()
    with pytest.raises(ProgrammeConflictError, match="revision history"):
        store.get_collection("alice", collection.collection_id)
    db.query(ProgrammeCollectionRecord).delete()
    db.commit()
    with pytest.raises(ProgrammeNotFoundError):
        store.get_collection("alice", collection.collection_id)


def test_unique_identity_integrity_conflict_rolls_back_audit_and_replay(
    db: Session,
    examples: dict[str, Any],
) -> None:
    store = _store(db)
    _create_programme(store, examples)
    duplicate = ProgrammeCreate.model_validate(examples["programme_create"]).model_copy(
        update={"idempotency_key": "duplicate.programme.identity.1"}
    )
    with pytest.raises(ProgrammeConflictError, match="already exists"):
        store.create_programme("alice", "alice.operator", duplicate)
    assert db.query(ProgrammeAuditRecord).count() == 1
    assert db.query(ProgrammeIdempotencyRecord).count() == 1


def test_concurrent_expected_revision_allows_exactly_one_writer(
    db: Session,
    examples: dict[str, Any],
) -> None:
    _create_programme(_store(db), examples)

    def create(version: str) -> str:
        with _Session() as session:
            payload = dict(examples["version_create"])
            payload.update(
                idempotency_key=f"concurrent.version.{version}",
                version=version,
            )
            try:
                ProgrammeStore(session).create_version(
                    "alice",
                    "alice.operator",
                    "programme.alpha",
                    ProgrammeVersionCreate.model_validate(payload),
                )
            except ProgrammeConflictError:
                return "conflict"
            return "created"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(create, ("2.0.0", "3.0.0")))
    assert sorted(results) == ["conflict", "created"]
    assert db.query(ProgrammeVersionRecord).count() == 1
    assert db.query(ProgrammeIdempotencyRecord).count() == 2


def test_cross_worker_optimistic_revision_races_raise_conflict(
    tmp_path: Path,
    examples: dict[str, Any],
) -> None:
    """Concurrent cross-worker commits before optimistic UPDATE statements fail with conflict."""

    db_url = sqlite_url_for_path(tmp_path / "programme_races.db")
    engine_a = create_engine(db_url, connect_args={"check_same_thread": False})
    engine_b = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        Base.metadata.create_all(engine_a)
        session_a_maker = sessionmaker(bind=engine_a, autoflush=False, expire_on_commit=False)
        session_b_maker = sessionmaker(bind=engine_b, autoflush=False, expire_on_commit=False)

        with session_a_maker() as seed_db:
            seed_store = _store(seed_db)
            _create_programme(seed_store, examples)
            version = _create_version(seed_store, examples)
            _activate(seed_store, version.version, 2, "race.activate.1")
            collection = seed_store.create_collection(
                "alice",
                "alice.operator",
                ProgrammeCollectionCreate.model_validate(examples["collection_create"]),
            )

        # 1. Programme optimistic revision race inside _advance_programme.
        prog_fired: list[bool] = []
        prog_update_prefix = f"UPDATE {ProgrammeRecord.__tablename__.upper()}"

        def _race_programme_update(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not prog_fired and statement.lstrip().upper().startswith(prog_update_prefix):
                prog_fired.append(True)
                with session_b_maker() as worker_b:
                    _create_version(
                        _store(worker_b),
                        examples,
                        key="race.programme.worker_b",
                        version="2.0.0",
                        expected_revision=3,
                    )

        event.listen(engine_a, "before_cursor_execute", _race_programme_update)
        try:
            with (
                session_a_maker() as worker_a,
                pytest.raises(ProgrammeConflictError, match="concurrent programme revision"),
            ):
                _create_version(
                    _store(worker_a),
                    examples,
                    key="race.programme.worker_a",
                    version="3.0.0",
                    expected_revision=3,
                )
        finally:
            event.remove(engine_a, "before_cursor_execute", _race_programme_update)
        assert prog_fired == [True]

        # 2. Collection optimistic revision race inside replace_collection_members.
        coll_fired: list[bool] = []
        coll_update_prefix = f"UPDATE {ProgrammeCollectionRecord.__tablename__.upper()}"
        member = CollectionMember(
            position=1,
            programme_id="programme.alpha",
            version=version.version,
        )

        def _race_collection_update(
            _conn: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if not coll_fired and statement.lstrip().upper().startswith(coll_update_prefix):
                coll_fired.append(True)
                with session_b_maker() as worker_b:
                    _store(worker_b).replace_collection_members(
                        "alice",
                        "alice.operator",
                        collection.collection_id,
                        CollectionMembersReplace(
                            idempotency_key="race.collection.worker_b",
                            expected_revision=1,
                            members=(member,),
                        ),
                    )

        event.listen(engine_a, "before_cursor_execute", _race_collection_update)
        try:
            with (
                session_a_maker() as worker_a,
                pytest.raises(ProgrammeConflictError, match="concurrent collection revision"),
            ):
                _store(worker_a).replace_collection_members(
                    "alice",
                    "alice.operator",
                    collection.collection_id,
                    CollectionMembersReplace(
                        idempotency_key="race.collection.worker_a",
                        expected_revision=1,
                        members=(member,),
                    ),
                )
        finally:
            event.remove(engine_a, "before_cursor_execute", _race_collection_update)
        assert coll_fired == [True]
    finally:
        engine_a.dispose()
        engine_b.dispose()
