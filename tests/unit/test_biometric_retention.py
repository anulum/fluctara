# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The declared biometric forgetters resolve and run
"""Every forgetter named for ``PUR-BIOMETRIC`` withdrawal exists and takes ``(user_id, db)``."""

from __future__ import annotations

import inspect
from contextlib import closing

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from fluctara.privacy import biometric_retention
from fluctara.privacy.biometric_retention import (
    BIOMETRIC_FORGETTERS,
    forget_biometric_data,
    resolve_forgetter,
)


def test_every_declared_forgetter_resolves_to_a_user_and_db_callable() -> None:
    """A renamed or moved forgetter fails here instead of silently keeping biometric data."""
    assert len(set(BIOMETRIC_FORGETTERS)) == len(BIOMETRIC_FORGETTERS) == 52
    for entry in BIOMETRIC_FORGETTERS:
        parameters = list(inspect.signature(resolve_forgetter(entry)).parameters)
        assert parameters == ["user_id", "db"], entry


@pytest.mark.parametrize(
    ("entry", "error"),
    [
        ("fluctara.privacy.registry", ValueError),
        (":forget", ValueError),
        ("fluctara.privacy.registry:PURPOSE_REGISTRY_VERSION", TypeError),
        ("fluctara.privacy.registry:no_such_forgetter", AttributeError),
    ],
)
def test_a_malformed_or_missing_forgetter_is_refused(entry: str, error: type[Exception]) -> None:
    """Names that are not ``module:callable`` raise rather than being skipped."""
    with pytest.raises(error):
        resolve_forgetter(entry)


def removes_two(user_id: str, db: Session) -> int:
    """A stand-in forgetter that reports two removed records."""
    del user_id, db
    return 2


def removes_none(user_id: str, db: Session) -> int:
    """A stand-in forgetter that finds nothing."""
    del user_id, db
    return 0


def test_forgetting_runs_every_declared_forgetter_and_reports_each(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The report names each forgetter with what it removed, and no transaction stays open."""
    stand_ins = {"store:removes_two": removes_two, "store:removes_none": removes_none}
    monkeypatch.setattr(biometric_retention, "BIOMETRIC_FORGETTERS", tuple(stand_ins))
    monkeypatch.setattr(biometric_retention, "resolve_forgetter", stand_ins.__getitem__)
    engine = create_engine("sqlite://")
    with closing(engine.connect()) as connection, Session(connection) as db:
        db.execute(text("SELECT 1"))
        assert forget_biometric_data("someone", db) == {
            "store:removes_two": 2,
            "store:removes_none": 0,
        }
        assert not db.in_transaction()
    engine.dispose()
