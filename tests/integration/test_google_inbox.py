# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health inbox persistence
"""Exercise durable change signals with real connector bindings and sealed SQLite rows."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import unseal
from fluctara.db.models import Base, GenericStore
from fluctara.health_data.connectors.core import ConnectorAccountStore, ConnectorRefused
from fluctara.health_data.connectors.google_inbox import GoogleIdentityInUse, GoogleInbox
from fluctara.health_data.connectors.google_notifications import GoogleHealthEvent
from fluctara.health_data.store import HealthDataStore
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.rights import RightsOperation

_EVENT = GoogleHealthEvent(
    "synthetic-health-id",
    "activity",
    "UPSERT",
    "steps",
    None,
    ((datetime(2026, 1, 2, tzinfo=UTC), datetime(2026, 1, 3, tzinfo=UTC)),),
)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Session]:
    """Enable PHI encryption before opening an isolated file database."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "inbox.db"))
    key = "FLUCTARA_PHI_ENCRYPTION_KEY"
    previous = os.environ.get(key)
    os.environ[key] = uuid4().hex
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()
        if previous is None:
            del os.environ[key]
        else:
            os.environ[key] = previous


def _connect(
    db: Session, owner: str = "owner", identity: str = _EVENT.health_user_id
) -> tuple[str, str]:
    """Bind through the connector and recover the internal generation from its sealed row."""
    consent = HealthDataStore(db).grant_consent(owner, source="google_health", scope=["steps"])
    ConnectorAccountStore(db).bind(
        owner,
        "google_health",
        consent_id=consent["id"],
        access_token=uuid4().hex,
        health_user_id=identity,
    )
    stored = db.scalar(
        select(GenericStore.data_json).where(
            GenericStore.engine == "health_connectors",
            GenericStore.entity_type == "connection",
            GenericStore.user_id == owner,
        )
    )
    assert stored and stored.startswith("phi1:")
    return json.loads(unseal(stored))["binding_id"], consent["id"]


def test_sealed_rescan_and_concurrent_delivery(db: Session) -> None:
    """Another session can recover work and a late acknowledgement cannot lose it."""
    inbox = GoogleInbox(db)
    binding, grant = _connect(db)
    inbox.register("owner", _EVENT.health_user_id, binding)
    HealthDataStore(db).import_observation(
        "owner",
        type_id="steps",
        source="google_health",
        source_record_id="steps01",
        started_at="2026-01-02T10:00:00Z",
        value=15,
        consent_id=grant,
    )
    inbox.deliver((_EVENT, _EVENT))
    marker = inbox.pending("owner", binding)
    assert marker
    inbox.register("owner", _EVENT.health_user_id, binding)
    row = db.execute(
        select(GenericStore.entity_id, GenericStore.data_json).where(
            GenericStore.entity_type == "google_inbox"
        )
    ).one()
    assert row.data_json.startswith("phi1:")
    assert marker not in row.data_json and _EVENT.health_user_id not in row.entity_id
    delete = replace(_EVENT, operation="DELETE", record_id="steps01")
    with Session(db.get_bind()) as worker:
        other = GoogleInbox(worker)
        assert other.pending("owner", binding) == marker
        other.deliver((_EVENT,))
        assert other.pending("owner", binding) == marker
        other.deliver((delete,))
    inbox.acknowledge("owner", binding, marker)
    fresh = inbox.pending("owner", binding)
    assert fresh and fresh != marker
    assert HealthDataStore(db).count_observations("owner") == 1
    inbox.acknowledge("owner", binding, fresh)
    inbox.deliver((delete, _EVENT))
    assert inbox.pending("owner", binding) is None
    inbox.deliver(tuple(replace(_EVENT, record_id=str(i)) for i in range(129)))
    newest = inbox.pending("owner", binding)
    assert newest
    inbox.acknowledge("owner", binding, newest)
    inbox.deliver((replace(_EVENT, record_id="128"),))
    assert inbox.pending("owner", binding) is None
    inbox.deliver((replace(_EVENT, record_id="0"),))
    assert inbox.pending("owner", binding)


def test_pending_since_coalesces_only_unseen_consented_windows(db: Session) -> None:
    """Keep the oldest interval across deliveries until its exact marker is acknowledged."""
    inbox = GoogleInbox(db)
    binding, _ = _connect(db)
    inbox.register("owner", _EVENT.health_user_id, binding)
    civil = datetime(2026, 1, 1, 22, 30)
    early = replace(_EVENT, intervals=(*_EVENT.intervals, (civil, civil)))
    older = datetime(2025, 12, 28, tzinfo=UTC)
    unrelated = replace(_EVENT, data_type="weight", intervals=((older, older),))
    inbox.deliver((unrelated, early))
    initial = inbox.pending("owner", binding)
    assert initial
    assert inbox.pending_since("owner", binding) == (initial, civil.replace(tzinfo=UTC))
    inbox.deliver((_EVENT,))
    inbox.acknowledge("owner", binding, initial)
    current = inbox.pending("owner", binding)
    assert current and current != initial
    assert inbox.pending_since("owner", binding) == (current, civil.replace(tzinfo=UTC))
    earliest = replace(unrelated, data_type="steps")
    inbox.deliver((earliest,))
    latest = inbox.pending("owner", binding)
    assert latest and latest != current
    assert inbox.pending_since("owner", binding) == (latest, older)
    inbox.acknowledge("owner", binding, latest)
    assert inbox.pending_since("owner", binding) is None
    inbox.deliver((earliest, replace(_EVENT, record_id="new")))
    fresh = inbox.pending("owner", binding)
    assert fresh
    assert inbox.pending_since("owner", binding) == (fresh, _EVENT.intervals[0][0])


def test_exact_grant_and_binding_required(db: Session) -> None:
    """Ignore stale bindings, unsupported types and replacement grants after withdrawal."""
    inbox = GoogleInbox(db)
    binding, grant = _connect(db)
    with pytest.raises(ConnectorRefused):
        inbox.register("owner", "unrelated", binding)
    inbox.register("owner", _EVENT.health_user_id, binding)
    inbox.deliver((replace(_EVENT, health_user_id="unknown"), replace(_EVENT, data_type="weight")))
    assert inbox.pending("owner", binding) is None
    store = HealthDataStore(db)
    store.withdraw_consent("owner", grant)
    store.grant_consent("owner", source="google_health", scope=["steps"])
    inbox.deliver((_EVENT,))
    assert inbox.pending("owner", binding) is None
    new_binding, _ = _connect(db)
    inbox.deliver((_EVENT,))
    assert inbox.pending("owner", new_binding) is None
    inbox.register("owner", _EVENT.health_user_id, new_binding)
    inbox.deliver((_EVENT,))
    marker = inbox.pending("owner", new_binding)
    assert marker
    inbox.acknowledge("owner", binding, marker)
    assert inbox.pending("owner", binding) is None
    assert inbox.pending("owner", new_binding) == marker
    inbox.unregister("owner", _EVENT.health_user_id)
    assert inbox.pending("owner", new_binding) is None


def test_unique_owner_and_account_erasure(db: Session) -> None:
    """A second account cannot replace or remove the first account's subscription."""
    inbox = GoogleInbox(db)
    first, _ = _connect(db)
    inbox.register("owner", _EVENT.health_user_id, first)
    second, _ = _connect(db, "second")
    with pytest.raises(GoogleIdentityInUse):
        inbox.register("second", _EVENT.health_user_id, second)
    inbox.unregister("second", _EVENT.health_user_id)
    inbox.deliver((_EVENT,))
    assert inbox.pending("owner", first)
    assert inbox.pending("second", second) is None
    GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "owner", "erase")
    assert inbox.pending("owner", first) is None
    inbox.register("second", _EVENT.health_user_id, second)
    assert inbox.pending("second", second) is None
    inbox.deliver((_EVENT,))
    assert inbox.pending("second", second)
