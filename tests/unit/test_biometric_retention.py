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

import pytest
from sqlalchemy import text

from fluctara.db.sessions import RecordingSample
from fluctara.privacy.biometric_retention import (
    BIOMETRIC_FORGETTERS,
    forget_biometric_data,
    resolve_forgetter,
)
from tests.biometric_storage import BiometricStores
from tests.biometric_storage import biometric_stores as biometric_stores


def test_every_declared_forgetter_resolves_to_a_user_and_db_callable() -> None:
    """A renamed or moved forgetter fails here instead of silently keeping biometric data."""
    assert len(set(BIOMETRIC_FORGETTERS)) == len(BIOMETRIC_FORGETTERS) == 53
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


def test_forgetting_runs_every_declared_forgetter_and_reports_each(
    biometric_stores: BiometricStores,
) -> None:
    """Report every registered store in order and finish the caller's transaction."""
    db = biometric_stores.db
    db.execute(text("SELECT 1"))
    assert db.in_transaction()
    report = forget_biometric_data("retention-owner", db)
    assert not db.in_transaction()
    expected = dict.fromkeys(BIOMETRIC_FORGETTERS, 0)
    expected["fluctara.api.v1.sessions:forget_session_recordings"] = 1
    expected["fluctara.personalization.orm_questionnaire:forget_questionnaire_responses"] = 2
    assert tuple(report) == BIOMETRIC_FORGETTERS
    assert report == expected
    assert biometric_stores.counts("retention-owner") == (0, 0)
    assert biometric_stores.counts("retention-neighbour") == (1, 2)

    assert forget_biometric_data("retention-owner", db) == dict.fromkeys(BIOMETRIC_FORGETTERS, 0)
    assert not db.in_transaction()
    biometric_stores.recordings.add_recording_batch(
        biometric_stores.recordings.list_recent_for_user("retention-owner")[0].id,
        [RecordingSample(t_s=2.0, heart_rate=67.0)],
    )
    repeated = forget_biometric_data("retention-owner", db)
    assert not db.in_transaction()
    assert (
        repeated["fluctara.api.v1.sessions:forget_session_recordings"]
        == sum(repeated.values())
        == 1
    )
    assert biometric_stores.counts("retention-owner") == (0, 0)
    assert biometric_stores.counts("retention-neighbour") == (1, 2)
