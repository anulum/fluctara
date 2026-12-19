# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rectification evidence, tombstones and legal holds in the SQLite journal
"""Rectification evidence, tombstones and legal holds in the SQLite journal."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from fluctara.privacy.rights import RightsJobStore, RightsOperation
from tests.unit.privacy_rights_support import (
    START,
    ManualClock,
    open_store,
)


def test_rectification_evidence_requires_matching_non_empty_fields(tmp_path: Path) -> None:
    """Before and after must describe the same, non-empty set of fields."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.RECTIFICATION, "rectify-1")
    with pytest.raises(ValueError, match="non-empty and identical"):
        store.record_rectification_evidence("subject-a", job["job_id"], {}, {})
    with pytest.raises(ValueError, match="non-empty and identical"):
        store.record_rectification_evidence(
            "subject-a", job["job_id"], {"display_name": "A"}, {"locale": "sk"}
        )
    store.close()


def test_rectification_evidence_needs_the_subjects_rectification_job(tmp_path: Path) -> None:
    """Evidence cannot be attached to a foreign job or to a job of another operation."""
    store = open_store(tmp_path / "rights.db")
    rectify = store.create_job("subject-a", RightsOperation.RECTIFICATION, "rectify-1")
    access = store.create_job("subject-a", RightsOperation.ACCESS, "access-1")
    with pytest.raises(ValueError, match="rectification job not found"):
        store.record_rectification_evidence(
            "subject-b", rectify["job_id"], {"locale": "en"}, {"locale": "sk"}
        )
    with pytest.raises(ValueError, match="rectification job not found"):
        store.record_rectification_evidence(
            "subject-a", access["job_id"], {"locale": "en"}, {"locale": "sk"}
        )
    assert store.rectification_evidence("subject-a", rectify["job_id"]) is None
    store.close()


def test_rectification_evidence_is_bound_to_the_first_recorded_values(tmp_path: Path) -> None:
    """Replaying a rectification job with different values is refused, not overwritten."""
    store = open_store(tmp_path / "rights.db")
    job = store.create_job("subject-a", RightsOperation.RECTIFICATION, "rectify-1")
    first = store.record_rectification_evidence(
        "subject-a", job["job_id"], {"locale": "en"}, {"locale": "sk"}
    )
    assert (
        store.record_rectification_evidence(
            "subject-a", job["job_id"], {"locale": "en"}, {"locale": "sk"}
        )
        == first
    )
    with pytest.raises(ValueError, match="bound to different rectification values"):
        store.record_rectification_evidence(
            "subject-a", job["job_id"], {"locale": "en"}, {"locale": "de"}
        )
    assert store.rectification_evidence("subject-a", job["job_id"]) == first
    store.close()


def test_rectification_evidence_is_unreadable_after_the_hmac_key_changes(tmp_path: Path) -> None:
    """Evidence is bound to the pseudonymous reference; a different key cannot rebind it."""
    path = tmp_path / "rights.db"
    original = open_store(path)
    job = original.create_job("subject-a", RightsOperation.RECTIFICATION, "rectify-1")
    recorded = original.record_rectification_evidence(
        "subject-a", job["job_id"], {"locale": "en"}, {"locale": "sk"}
    )
    assert original.rectification_evidence("subject-a", job["job_id"]) == recorded
    original.close()

    rotated = RightsJobStore(str(path), hmac_key=b"a-different-rights-key")
    assert rotated.rectification_evidence("subject-a", job["job_id"]) is None
    with pytest.raises(RuntimeError, match="rectification evidence write failed"):
        rotated.record_rectification_evidence(
            "subject-a", job["job_id"], {"locale": "en"}, {"locale": "sk"}
        )
    rotated.close()


def test_tombstone_for_an_undeclared_component_is_refused(tmp_path: Path) -> None:
    """Restore suppression only exists for declared manifest components."""
    store = open_store(tmp_path / "rights.db")
    with pytest.raises(ValueError, match="unknown manifest component"):
        store.add_tombstone("subject-a", "CMP-UNDECLARED", "job-a")
    store.close()


def _hold(
    store: RightsJobStore,
    *,
    component_id: str = "CMP-ORM",
    review_at: str,
    expires_at: str | None = None,
) -> str:
    """Record a coded hold for ``subject-a`` on ``component_id``."""
    return store.record_hold(
        "subject-a",
        component_id,
        reason_code="billing.statutory_record",
        authority_code="privacy.owner",
        authority_version="2026-07-30.1",
        review_at=review_at,
        expires_at=expires_at,
    )


def test_hold_for_an_undeclared_component_is_refused(tmp_path: Path) -> None:
    """A hold must name a declared manifest component."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="unknown manifest component"):
        _hold(
            store, component_id="CMP-UNDECLARED", review_at=(START + timedelta(days=1)).isoformat()
        )
    store.close()


def test_hold_review_without_a_timezone_is_refused(tmp_path: Path) -> None:
    """Review and expiry instants must carry an offset."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="must include a timezone"):
        _hold(store, review_at="2026-10-01T00:00:00")
    store.close()


def test_hold_that_has_already_expired_is_refused(tmp_path: Path) -> None:
    """A hold cannot be created with an expiry at or before the store clock."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="hold expiry must be in the future"):
        _hold(
            store,
            review_at=(START + timedelta(days=1)).isoformat(),
            expires_at=START.isoformat(),
        )
    store.close()


def test_hold_review_in_the_past_is_refused(tmp_path: Path) -> None:
    """A hold's first review must still lie ahead."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="hold review must be in the future"):
        _hold(store, review_at=(START - timedelta(seconds=1)).isoformat())
    store.close()


def test_hold_review_after_its_expiry_is_refused(tmp_path: Path) -> None:
    """A hold must be reviewed before it lapses."""
    store = open_store(tmp_path / "rights.db", ManualClock())
    with pytest.raises(ValueError, match="hold review cannot be after expiry"):
        _hold(
            store,
            review_at=(START + timedelta(days=2)).isoformat(),
            expires_at=(START + timedelta(days=1)).isoformat(),
        )
    store.close()


def test_expired_newer_hold_gives_way_to_an_older_open_ended_hold(tmp_path: Path) -> None:
    """Once a newer hold lapses, the older hold that is still in force governs erasure."""
    clock = ManualClock()
    store = open_store(tmp_path / "rights.db", clock)
    open_ended = _hold(store, review_at=(START + timedelta(days=30)).isoformat())
    clock.advance(60)
    lapsing = _hold(
        store,
        review_at=(clock() + timedelta(minutes=30)).isoformat(),
        expires_at=(clock() + timedelta(hours=1)).isoformat(),
    )
    active = store.active_hold("subject-a", "CMP-ORM")
    assert active is not None
    assert active["hold_id"] == lapsing

    clock.advance(3600)
    active = store.active_hold("subject-a", "CMP-ORM")
    assert active is not None
    assert active["hold_id"] == open_ended
    store.close()
