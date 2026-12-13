# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Partner roster isolation
"""Check partner snapshots and bounded webhook reads against real stores."""

import json

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from fluctara.db.models import Base, GenericStore
from fluctara.hub.integrations import IntegrationHub


def test_partner_snapshots_cannot_redirect_webhook_reads() -> None:
    """A caller editing a returned partner cannot import another partner's webhook."""
    hub = IntegrationHub()
    issued = hub.register_partner("First")
    pid = issued.partner.partner_id
    other = hub.register_partner("Other").partner
    foreign = hub.create_webhook(other.partner_id, "https://other.example/events", [])
    assert foreign is not None
    current = hub.get_partner(pid)
    assert current is not None
    current["webhooks"].append(foreign.webhook_id)
    assert hub.list_webhooks(pid) == []
    visible = hub.list_partners()
    first = next(row for row in visible if row["partner_id"] == pid)
    first["webhooks"].append(foreign.webhook_id)
    checked = hub.validate_api_key(issued.api_key)
    assert checked is not None and checked.webhooks == []
    checked.webhooks.append(foreign.webhook_id)
    changed = hub.update_partner_tier(pid, "professional")
    assert changed is not None and changed.webhooks == []
    changed.webhooks.append(foreign.webhook_id)
    rotated = hub.rotate_api_key(pid)
    assert rotated is not None and rotated.partner.webhooks == []
    rotated.partner.webhooks.append(foreign.webhook_id)
    final = hub.get_partner(pid)
    assert final is not None and final["webhooks"] == []


def test_webhook_events_are_snapshots() -> None:
    """Editing input, creation output and listed events leaves subscriptions unchanged."""
    hub = IntegrationHub()
    pid = hub.register_partner("Alerts").partner.partner_id
    events = ["session.start"]
    created = hub.create_webhook(pid, "https://alerts.example/events", events)
    assert created is not None
    events.clear()
    assert created.events == ["session.start"]
    created.events.clear()
    listed = hub.list_webhooks(pid)
    assert listed[0]["events"] == ["session.start"]
    listed[0]["events"].clear()
    listed[0]["url"] = "https://other.example"
    saved = hub.list_webhooks(pid)
    assert saved[0]["events"] == ["session.start"]
    assert saved[0]["url"] == "https://alerts.example/events"


@pytest.mark.parametrize(("size", "reads"), [(12, 2), (498, 2), (499, 3)])
def test_database_roster_ignores_foreign_and_missing_entries(size: int, reads: int) -> None:
    """Resolve a persisted, partially stale roster in order with bounded SQL reads."""
    engine = create_engine("sqlite://")
    try:
        Base.metadata.tables[GenericStore.__tablename__].create(engine)
        with Session(engine) as db:
            hub = IntegrationHub(db)
            pid = hub.register_partner("Local").partner.partner_id
            other = hub.register_partner("Remote").partner.partner_id
            foreign = hub.create_webhook(other, "https://other.example", [])
            assert foreign is not None
            ids = []
            for i in range(size):
                hook = hub.create_webhook(pid, f"https://local.example/{i}", ["session.end"])
                assert hook is not None
                ids.append(hook.webhook_id)
            row = (
                db.query(GenericStore)
                .filter_by(engine="hub", entity_type="partner", entity_id=pid)
                .one()
            )
            record = json.loads(row.data_json)
            record["webhooks"] = [foreign.webhook_id, "gone", *reversed(ids)]
            row.data_json = json.dumps(record)
            db.commit()
        statements: list[str] = []

        def observe(_connection: object, _cursor: object, statement: str, *_args: object) -> None:
            """Count statements without retaining parameters or record data."""
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", observe)
        with Session(engine) as fresh:
            result = IntegrationHub(fresh).list_webhooks(pid)
        assert [hook["webhook_id"] for hook in result] == ids[::-1]
        assert len(statements) == reads
    finally:
        engine.dispose()
