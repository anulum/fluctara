# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stored cognitive assessment results under their own explicit choice
"""Keep a person's scored cognitive assessments, only under ``PUR-COGNITIVE``.

The GENUS battery (clock drawing, trail making, face-name, n-back, Stroop, verbal fluency
and the clinical scales) screens memory and attention, so its results are health data
(GDPR Art. 9). Owner decision #23 (2026-12-03) keeps them under their own purpose,
``PUR-COGNITIVE``, with an explicit grant, and deletes them when the grant ends
(``RET-COGNITIVE``).

:class:`CognitiveResultStore` seals each result at rest and rebuilds the account's battery
from what it stored, so a baseline and its change survive a restart. A write reserves the
subject before its final consent check (SQLite's write lock, a PostgreSQL transaction lock),
and :func:`forget_cognitive_results` takes the same reservation: a withdrawal therefore
either runs after the write and deletes it, or before it and the write is refused. Each
stored result and each erasure appends a metadata-only event to the account's privacy audit
trail (``GET /api/v1/privacy/audit``); scores never enter the audit trail.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from fluctara.clinical.cognitive_battery import CognitiveBattery, TestResult, TestType
from fluctara.db.models import AuditEntry, GenericStore
from fluctara.db.persistent import PersistentEngineMixin

COGNITIVE_PURPOSE = "PUR-COGNITIVE"
"""The purpose a stored cognitive result is processed under."""

AssessmentPhase = Literal["pre", "post", "score"]
"""When a result was taken: before or after stimulation, or a stand-alone score."""

_RESULT = "result"
_ADVISORY_NAMESPACE = 5523539
"""PostgreSQL advisory lock namespace for cognitive results (therapy reports use 5523538)."""


class CognitiveResultStore(PersistentEngineMixin):
    """Seal each scored cognitive assessment at rest, owned by its account."""

    _engine_name = "cognitive_results"
    _seal_at_rest = True

    def __init__(self, db: Session) -> None:
        """Bind the assessment store to the supplied database session.

        Parameters
        ----------
        db : Session
            Request session; every operation of the store needs one.
        """
        self._init_persistent(db)

    def reserve(self, user_id: str) -> None:
        """Hold the subject's write reservation until the request commits or rolls back.

        Parameters
        ----------
        user_id : str
            Account whose results the caller is about to change.
        """
        db = self._session()
        if db.get_bind().dialect.name == "sqlite":
            self._begin_immediate_if_sqlite()
        else:
            db.execute(
                text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:subject))"),
                {"namespace": _ADVISORY_NAMESPACE, "subject": user_id},
            )

    def results(self, user_id: str) -> list[dict[str, Any]]:
        """Return the account's stored results, oldest first.

        Parameters
        ----------
        user_id : str
            Account whose results are read; no other account's result is returned.

        Returns
        -------
        list[dict[str, Any]]
            Each result's fields as recorded, with the ``phase`` it was taken in.
        """
        stored = self._list_entities(_RESULT, user_id=user_id, limit=None)
        return sorted(stored, key=lambda item: (str(item["timestamp"]), int(item["sequence"])))

    def battery(self, user_id: str) -> CognitiveBattery:
        """Return a battery holding the account's stored results, for baselines and changes.

        Parameters
        ----------
        user_id : str
            Account the battery scores for.

        Returns
        -------
        CognitiveBattery
            A battery for this request only; nothing is shared between requests or accounts.
        """
        history = [_test_result(item) for item in self.results(user_id)]
        return CognitiveBattery(_results={user_id: history} if history else {})

    def record(self, result: TestResult, phase: AssessmentPhase) -> None:
        """Store ``result`` and its audit event in one transaction.

        The caller has reserved the subject and checked the choice within the same
        transaction (see :func:`record_cognitive_result`).

        Parameters
        ----------
        result : TestResult
            The scored assessment.
        phase : AssessmentPhase
            When it was taken.
        """
        sequence = self._count_entities(_RESULT, user_id=result.user_id)
        payload = {**asdict(result), "phase": phase, "sequence": sequence}
        self._session().add(
            _audit(
                result.user_id,
                "cognitive_result_recorded",
                result.result_id,
                {"test_type": str(result.test_type), "phase": phase},
            )
        )
        self._store(_RESULT, result.result_id, payload, user_id=result.user_id)

    def _session(self) -> Session:
        """Return the bound request session."""
        assert self._db is not None
        return self._db


def record_cognitive_result(
    db: Session,
    user_id: str,
    phase: AssessmentPhase,
    score: Callable[[CognitiveBattery], TestResult],
    require_choice: Callable[[str], None],
) -> TestResult:
    """Score with the account's stored history and keep the result if the choice allows it.

    Parameters
    ----------
    db : Session
        Request session.
    user_id : str
        Account taking the assessment.
    phase : AssessmentPhase
        When it was taken.
    score : Callable[[CognitiveBattery], TestResult]
        Runs the test's scorer on the account's battery and returns the new result.
    require_choice : Callable[[str], None]
        Raises when ``PUR-COGNITIVE`` does not allow collection; called after the
        reservation, so a withdrawal cannot slip between the check and the write.

    Returns
    -------
    TestResult
        The stored result, with its baseline and change against the account's first result
        of the same test.

    Raises
    ------
    BaseException
        Propagate a failed cognitive result write after rollback.
    """
    store = CognitiveResultStore(db)
    try:
        store.reserve(user_id)
        require_choice(user_id)
        result = score(store.battery(user_id))
        store.record(result, phase)
    except BaseException:
        db.rollback()
        raise
    return result


def forget_cognitive_results(user_id: str, db: Session) -> int:
    """Delete every stored cognitive result of an account, as ``RET-COGNITIVE`` requires.

    Runs when ``PUR-COGNITIVE`` is withdrawn or refused. Account erasure removes the same rows
    through the generic store component; this path keeps the withdrawal immediate and audited.

    Parameters
    ----------
    user_id : str
        Account whose results are deleted.
    db : Session
        Request session; committed here.

    Returns
    -------
    int
        Number of results deleted.

    Raises
    ------
    BaseException
        Propagate a failed erasure after rollback.
    """
    store = CognitiveResultStore(db)
    try:
        store.reserve(user_id)
        removed = (
            db.query(GenericStore)
            .filter_by(engine=CognitiveResultStore._engine_name, user_id=user_id)
            .delete(synchronize_session=False)
        )
        if removed:
            db.add(_audit(user_id, "cognitive_results_erased", None, {"count": removed}))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return int(removed)


def _test_result(item: dict[str, Any]) -> TestResult:
    """Rebuild a :class:`TestResult` from its stored fields."""
    return TestResult(
        result_id=str(item["result_id"]),
        user_id=str(item["user_id"]),
        test_type=TestType(item["test_type"]),
        raw_score=float(item["raw_score"]),
        normalized_score=float(item["normalized_score"]),
        baseline_score=None if item["baseline_score"] is None else float(item["baseline_score"]),
        change_pct=None if item["change_pct"] is None else float(item["change_pct"]),
        interpretation=str(item["interpretation"]),
        timestamp=str(item["timestamp"]),
    )


def _audit(
    user_id: str, action: str, resource_id: str | None, details: dict[str, Any]
) -> AuditEntry:
    """Return a metadata-only audit event for the account's privacy history."""
    return AuditEntry(
        user_id=user_id,
        action=action,
        resource_type="cognitive_result",
        resource_id=resource_id,
        details_json=json.dumps(details, sort_keys=True),
    )


__all__ = [
    "COGNITIVE_PURPOSE",
    "AssessmentPhase",
    "CognitiveResultStore",
    "forget_cognitive_results",
    "record_cognitive_result",
]
