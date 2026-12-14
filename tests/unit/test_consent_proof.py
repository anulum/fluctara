# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The minimised consent proof kept after an erasure
"""An erasure keeps a minimised proof of each consent decision for three years, and no more."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fluctara.privacy import consent_proof
from fluctara.privacy.adapters import CentralRightsAdapter
from fluctara.privacy.consent_proof import ConsentProof
from fluctara.privacy.registry import COMPONENTS, MANIFEST_VERSION, RETENTION_PROFILES
from fluctara.privacy.rights import (
    AdapterResult,
    ComponentStatus,
    RightsCoordinator,
    RightsJobStore,
    RightsOperation,
)

ERASED = datetime(2026, 12, 9, 10, 30, tzinfo=UTC)


class _Clock:
    """A settable clock for the rights journal."""

    def __init__(self, now: datetime) -> None:
        """Start at ``now``."""
        self.now = now

    def __call__(self) -> datetime:
        """Return the current setting."""
        return self.now


def _store(path: Path, clock: _Clock) -> RightsJobStore:
    """Open a rights journal at ``path`` with a test key and ``clock``."""
    return RightsJobStore(str(path), hmac_key=b"consent-proof-test-key", clock=clock)


class _ErasingAdapter:
    """A component holding one consent decision, which its erasure deletes."""

    manifest_version = MANIFEST_VERSION

    def __init__(self, component_id: str, log: list[str]) -> None:
        """Serve ``component_id`` and record each call in ``log``."""
        self.component_id = component_id
        self.log = log
        self.decisions = [
            ConsentProof(component_id, "marketing", "notice-v2", True, "2026-01-02T03:04:05+00:00")
        ]

    def consent_proofs(self, subject_id: str) -> list[ConsentProof]:
        """Return the decisions still held."""
        self.log.append(f"proofs:{self.component_id}")
        return list(self.decisions)

    def process(self, operation: RightsOperation, subject_id: str, job_id: str) -> AdapterResult:
        """Erase the decisions."""
        del operation, subject_id, job_id
        self.log.append(f"process:{self.component_id}")
        self.decisions = []
        return AdapterResult(ComponentStatus.COMPLETED, "stub.erased")


class _PlainAdapter:
    """A component without consent records."""

    manifest_version = MANIFEST_VERSION

    def __init__(self, component_id: str) -> None:
        """Serve ``component_id``."""
        self.component_id = component_id

    def process(self, operation: RightsOperation, subject_id: str, job_id: str) -> AdapterResult:
        """Complete without data."""
        del operation, subject_id, job_id
        return AdapterResult(ComponentStatus.COMPLETED, "stub.completed")


def test_the_retention_profile_records_the_owner_decision() -> None:
    """``RET-CONSENT-PROOF`` is approved: keep the minimised proof, delete it after three years."""
    profile = RETENTION_PROFILES["RET-CONSENT-PROOF"]
    assert profile.approved
    assert profile.trigger == "account_closure_or_valid_erasure"
    assert profile.action == "retain_minimised_consent_proof_then_delete"
    assert profile.period == "three_years_after_erasure"
    rights = next(component for component in COMPONENTS if component.id == "CMP-RIGHTS")
    assert "consent_proofs" in rights.families


def test_codes_pass_and_free_text_becomes_a_digest() -> None:
    """Only short codes are kept as they are; anything else is reduced to a digest."""
    assert consent_proof.as_code("PUR-BIOMETRIC", missing="x") == "PUR-BIOMETRIC"
    assert consent_proof.as_code("", missing="notice.unversioned") == "notice.unversioned"
    assert consent_proof.as_code(None, missing="purpose.unknown") == "purpose.unknown"
    digest = consent_proof.as_code("Alice's study about sleep", missing="x")
    assert digest.startswith("sha256:") and len(digest) == len("sha256:") + 32
    assert "Alice" not in digest


def test_times_are_utc_and_non_times_are_dropped() -> None:
    """Datetimes and ISO strings become UTC; free text and empty values become ``None``."""
    naive = datetime(2026, 5, 6, 7, 8, 9)
    assert consent_proof.as_time(naive) == "2026-05-06T07:08:09+00:00"
    assert consent_proof.as_time("2026-05-06T09:08:09+02:00") == "2026-05-06T07:08:09+00:00"
    assert consent_proof.as_time("yesterday at the clinic") is None
    assert consent_proof.as_time("") is None
    assert consent_proof.as_time(None) is None


def test_the_retention_period_is_three_calendar_years() -> None:
    """The proof lives three calendar years; a 29 February erasure ends on 28 February."""
    assert consent_proof.retained_until(ERASED) == "2029-12-09T10:30:00+00:00"
    leap = datetime(2028, 2, 29, 12, 0, tzinfo=UTC)
    assert consent_proof.retained_until(leap) == "2031-02-28T12:00:00+00:00"


def test_data_collection_consents_keep_no_ip_address() -> None:
    """Purpose-bound and study-scoped data-collection consents reduce to codes and times."""
    purpose = consent_proof.datacollection_proof(
        {
            "consent_id": "c1",
            "purpose": "research",
            "ip_address": "203.0.113.7",
            "granted": False,
            "granted_at": "2026-03-01T08:00:00+00:00",
            "revoked_at": "2026-04-01T08:00:00+00:00",
        }
    )
    assert purpose == ConsentProof(
        "CMP-GENERIC",
        "research",
        "notice.unversioned",
        False,
        "2026-03-01T08:00:00+00:00",
        "2026-04-01T08:00:00+00:00",
    )
    study = consent_proof.datacollection_proof(
        {"study_id": "s-17", "scope": "full", "version": "1.2", "granted": True}
    )
    assert study.purpose_id == "study:s-17:full"
    assert study.notice_version == "1.2"
    assert study.decided_at == "time.unknown"
    assert study.withdrawn_at is None


def test_the_store_keeps_each_decision_once_and_hides_the_account_id(tmp_path: Path) -> None:
    """A retried capture keeps nothing twice, and only the keyed account hash is stored."""
    clock = _Clock(ERASED)
    store = _store(tmp_path / "rights.db", clock)
    proof = ConsentProof("CMP-MAIL", "marketing", "abc123", True, "2026-01-02T03:04:05+00:00")
    assert store.retain_consent_proofs("alice", "job-1", []) == 0
    assert store.retain_consent_proofs("alice", "job-1", [proof]) == 1
    assert store.retain_consent_proofs("alice", "job-2", [proof]) == 0
    kept = store.consent_proofs("alice")
    assert kept == [
        {
            "component_id": "CMP-MAIL",
            "purpose_id": "marketing",
            "notice_version": "abc123",
            "granted": True,
            "decided_at": "2026-01-02T03:04:05+00:00",
            "withdrawn_at": None,
            "source_job_id": "job-1",
            "retained_until": "2029-12-09T10:30:00+00:00",
        }
    ]
    store.close()
    with closing(sqlite3.connect(tmp_path / "rights.db")) as conn, conn:
        refs = [row[0] for row in conn.execute("SELECT subject_ref FROM rights_consent_proofs")]
    assert refs == [store.subject_ref("alice")]
    assert "alice" not in refs[0]


def test_expired_proofs_are_deleted_and_current_ones_kept(tmp_path: Path) -> None:
    """The purge deletes a proof once its three years have passed, not a moment earlier."""
    clock = _Clock(ERASED)
    store = _store(tmp_path / "rights.db", clock)
    old = ConsentProof("CMP-RIGHTS", "PUR-BIOMETRIC", "2026-07-30.1", True, "2026-02-01T00:00:00")
    store.retain_consent_proofs("alice", "job-1", [old])
    clock.now = datetime(2027, 6, 1, tzinfo=UTC)
    newer = ConsentProof("CMP-RIGHTS", "PUR-PERSONALISE", "2026-07-30.1", False, "2027-01-01")
    store.retain_consent_proofs("bob", "job-2", [newer])
    clock.now = datetime(2029, 12, 9, 10, 29, 59, tzinfo=UTC)
    assert store.purge_expired_consent_proofs() == 0
    clock.now = datetime(2029, 12, 9, 10, 30, tzinfo=UTC)
    assert store.purge_expired_consent_proofs() == 1
    assert store.consent_proofs("alice") == []
    assert len(store.consent_proofs("bob")) == 1
    store.close()


def test_a_failed_capture_keeps_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A capture that fails part-way rolls back, so no partial set of proofs is left."""
    store = _store(tmp_path / "rights.db", _Clock(ERASED))

    def broken(*_args: object) -> int:
        raise RuntimeError("disk full")

    monkeypatch.setattr(consent_proof, "insert_proofs", broken)
    proof = ConsentProof("CMP-MAIL", "marketing", "abc", True, "2026-01-02T03:04:05+00:00")
    with pytest.raises(RuntimeError):
        store.retain_consent_proofs("alice", "job-1", [proof])
    monkeypatch.setattr(consent_proof, "delete_expired", broken)
    with pytest.raises(RuntimeError):
        store.purge_expired_consent_proofs()
    monkeypatch.undo()
    assert store.consent_proofs("alice") == []
    store.close()


def test_the_central_adapter_reports_every_purpose_decision(tmp_path: Path) -> None:
    """Every grant and withdrawal in ``rights_grants`` becomes a proof, oldest first."""
    clock = _Clock(datetime(2026, 1, 1, tzinfo=UTC))
    store = _store(tmp_path / "rights.db", clock)
    store.record_grant("alice", "PUR-BIOMETRIC", "2026-07-30.1", granted=True, decision_code="ui")
    clock.now = datetime(2026, 2, 1, tzinfo=UTC)
    store.record_grant("alice", "PUR-BIOMETRIC", "2026-07-30.1", granted=False, decision_code="ui")
    proofs = CentralRightsAdapter(store).consent_proofs("alice")
    assert [(p.purpose_id, p.granted, p.decided_at) for p in proofs] == [
        ("PUR-BIOMETRIC", True, "2026-01-01T00:00:00+00:00"),
        ("PUR-BIOMETRIC", False, "2026-02-01T00:00:00+00:00"),
    ]
    assert {p.component_id for p in proofs} == {"CMP-RIGHTS"}
    store.close()


def test_an_erasure_captures_the_proofs_before_any_component_deletes(tmp_path: Path) -> None:
    """The coordinator collects every component's proofs first; a retry keeps them as they are."""
    log: list[str] = []
    store = _store(tmp_path / "rights.db", _Clock(ERASED))
    mail = _ErasingAdapter("CMP-MAIL", log)
    adapters = [
        mail if component.id == "CMP-MAIL" else _PlainAdapter(component.id)
        for component in COMPONENTS
    ]
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("alice", RightsOperation.ERASURE, "erase-1")
    outcome = coordinator.run_job("alice", job["job_id"])
    assert outcome is not None
    assert log == ["proofs:CMP-MAIL", "process:CMP-MAIL"]
    kept = store.consent_proofs("alice")
    assert [(p["component_id"], p["purpose_id"], p["source_job_id"]) for p in kept] == [
        ("CMP-MAIL", "marketing", job["job_id"])
    ]
    store.close()


class _UnreadableAdapter(_ErasingAdapter):
    """A component whose consent records cannot be read."""

    def consent_proofs(self, subject_id: str) -> list[ConsentProof]:
        """Fail to read."""
        self.log.append(f"proofs:{self.component_id}")
        raise RuntimeError("store unreadable")


def test_an_unreadable_component_does_not_stop_the_erasure(tmp_path: Path) -> None:
    """A component whose proofs cannot be read is still erased, and the others' proofs kept."""
    log: list[str] = []
    store = _store(tmp_path / "rights.db", _Clock(ERASED))
    mail = _ErasingAdapter("CMP-MAIL", log)
    broken = _UnreadableAdapter("CMP-ORM", log)
    replaced = {"CMP-MAIL": mail, "CMP-ORM": broken}
    adapters = [
        replaced.get(component.id) or _PlainAdapter(component.id) for component in COMPONENTS
    ]
    coordinator = RightsCoordinator(store, adapters)
    job = coordinator.create_job("alice", RightsOperation.ERASURE, "erase-2")
    outcome = coordinator.run_job("alice", job["job_id"])
    assert outcome is not None
    assert "process:CMP-ORM" in log and "process:CMP-MAIL" in log
    assert [p["component_id"] for p in store.consent_proofs("alice")] == ["CMP-MAIL"]
    store.close()
