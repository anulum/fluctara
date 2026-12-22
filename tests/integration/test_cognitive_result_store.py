# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — transactions of the cognitive result store
"""Check on SQLite and PostgreSQL that a write or an erasure happens whole or not at all."""

from __future__ import annotations

from collections.abc import Iterator
from typing import cast

import pytest
from sqlalchemy import Table, create_engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from fluctara.clinical import cognitive_battery
from fluctara.clinical.cognitive_results import (
    CognitiveResultStore,
    forget_cognitive_results,
    record_cognitive_result,
)
from fluctara.db.models import AuditEntry, Base

_ACCOUNT = "cog-0123456789ab"


class ChoiceWithdrawn(Exception):
    """The account no longer allows its results to be kept."""


@pytest.fixture
def db(studio_database_url: str) -> Iterator[Session]:
    """Open one session on a new database with the service's own schema."""
    engine = create_engine(studio_database_url)
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


def _allowed(user_id: str) -> None:
    """Accept the write, as a granted choice does."""
    assert user_id == _ACCOUNT


def _withdrawn(user_id: str) -> None:
    """Refuse the write, as a withdrawn choice does."""
    raise ChoiceWithdrawn(user_id)


def _face_name(battery: cognitive_battery.CognitiveBattery) -> cognitive_battery.TestResult:
    """Score one face-name test on the account's battery."""
    return battery.score_face_name(_ACCOUNT, 6, 8)


def _actions(db: Session) -> list[str]:
    """Return the account's audited actions, oldest first."""
    rows = db.query(AuditEntry).filter_by(user_id=_ACCOUNT).order_by(AuditEntry.id)
    return [str(row.action) for row in rows]


def test_a_choice_withdrawn_after_the_reservation_keeps_nothing(db: Session) -> None:
    """The refusal leaves no row, no audit event and no open reservation."""
    with pytest.raises(ChoiceWithdrawn):
        record_cognitive_result(db, _ACCOUNT, "score", _face_name, _withdrawn)

    assert not db.in_transaction()
    assert CognitiveResultStore(db).results(_ACCOUNT) == []
    assert _actions(db) == []


def test_only_an_erasure_that_removed_something_is_audited(db: Session) -> None:
    """The second erasure finds nothing and adds no event to the account's history."""
    record_cognitive_result(db, _ACCOUNT, "pre", _face_name, _allowed)
    record_cognitive_result(db, _ACCOUNT, "post", _face_name, _allowed)

    assert forget_cognitive_results(_ACCOUNT, db) == 2
    assert forget_cognitive_results(_ACCOUNT, db) == 0
    assert CognitiveResultStore(db).results(_ACCOUNT) == []
    assert _actions(db) == [
        "cognitive_result_recorded",
        "cognitive_result_recorded",
        "cognitive_results_erased",
    ]


def test_an_erasure_that_cannot_be_audited_removes_nothing(db: Session) -> None:
    """Without its audit table the erasure fails and the stored results stay."""
    kept = record_cognitive_result(db, _ACCOUNT, "score", _face_name, _allowed)
    cast(Table, AuditEntry.__table__).drop(db.get_bind())

    with pytest.raises(DBAPIError):
        forget_cognitive_results(_ACCOUNT, db)

    assert not db.in_transaction()
    assert [item["result_id"] for item in CognitiveResultStore(db).results(_ACCOUNT)] == [
        kept.result_id
    ]
