# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Original export replay and bounded store reads
"""Resolve real ledger intents without inventing missing orchestration custody."""

import sqlite3
from contextlib import closing

import pytest

from fluctara.billing.resource_ledger import ResourceConflict, ResourceIntent
from tests.integration.test_studio_export_store import ExportStores, intent, manifest
from tests.integration.test_studio_export_store import stores as stores


def test_original_intent_replay_is_owner_scoped_and_missing_intents_remain_absent(
    stores: ExportStores,
) -> None:
    """Lookup returns the original frozen reservation and never creates work for a missing key."""
    assert stores.jobs.for_intent("owner", "absent") is None
    frozen = manifest()
    operation = stores.ledger.reserve(intent(frozen), now=110, within=stores.jobs.admission(frozen))
    replay = stores.jobs.for_intent("owner", "export")
    assert replay is not None and replay.operation_id == operation.operation_id
    assert replay.manifest == frozen and replay.state == "queued"
    assert stores.jobs.for_intent("foreign", "export") is None
    assert stores.ledger.usage("owner", "exports", now=110).reserved == 1


@pytest.mark.parametrize("fault", ["other-resource", "missing-job"])
def test_replay_refuses_conflicting_resource_and_missing_job_without_refund(
    stores: ExportStores, fault: str
) -> None:
    """An existing intent never changes products or acquires replacement input after corruption."""
    if fault == "other-resource":
        request = ResourceIntent(
            "owner",
            "original",
            "audio_generations",
            "0" * 64,
            "technical.v1",
            "FREE",
            110,
            86510,
            50,
        )
        operation = stores.ledger.reserve(request, now=110)
    else:
        frozen = manifest()
        operation = stores.ledger.reserve(
            intent(frozen, key="original"), now=110, within=stores.jobs.admission(frozen)
        )
        with closing(sqlite3.connect(stores.path)) as db, db:
            db.execute(
                "DELETE FROM studio_export_jobs WHERE operation_id=?", (operation.operation_id,)
            )
    with pytest.raises(ResourceConflict):
        stores.jobs.for_intent("owner", "original")
    with pytest.raises(KeyError):
        stores.jobs.dispatch_owner(operation.operation_id)
    assert stores.ledger.get("owner", operation.operation_id).status == "reserved"
    assert stores.ledger.usage("owner", operation.resource, now=110).reserved == 1


@pytest.mark.parametrize("limit", [0, 101, True])
def test_history_and_recovery_reads_require_strict_bounded_page_sizes(
    stores: ExportStores, limit: int
) -> None:
    """Both public read paths refuse unbounded and boolean page sizes on the actual store."""
    with pytest.raises(ValueError, match="page"):
        stores.jobs.page("owner", limit=limit)
    with pytest.raises(ValueError, match="page"):
        stores.jobs.started(stores.ledger, limit=limit)
    assert stores.jobs.page("owner").jobs == []
    assert stores.jobs.started(stores.ledger) == []
