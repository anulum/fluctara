# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM SCIP Compat Store
"""Persistent, sealed store for the ``/api/v3/scip`` compat surface.

The SCIP compat routes kept the entire clinical state — patients, sessions,
outcomes, adverse events, cohorts, jobs, the access-audit log and import
records — in eight process-local structures behind one ``RLock``, so a restart
destroyed every patient record and the PHI lived in plaintext in memory. This
store moves that state into the shared :class:`~fluctara.db.models.GenericStore`
and seals every payload at rest (see :mod:`fluctara.db.field_seal`) — patients
carry demographics and hashed identifiers, sessions carry physiological
coherence readings, outcomes carry instrument scores: all of it is protected
health information.

Entity model (engine ``scip_compat``; every row owned by the creating account
on the ``GenericStore.user_id`` column):

``patient``
    One clinical patient record; ``entity_id`` is the server-generated UUID.

``session``
    One recorded therapy session. The session id is *caller-chosen*, so the
    ``entity_id`` is the composite ``f"{user_id}:{session_id}"`` (injective —
    a bearer-token subject never contains a colon). The in-memory dict keyed
    sessions globally, which let one account overwrite another account's
    session by choosing the same id; the composite key removes that clobber
    while keeping same-account re-record semantics.

``outcome`` / ``adverse_event`` / ``cohort`` / ``job``
    Server-generated ids, one row each.

``audit``
    One row per patient holding the hash-chained access log (see below).

``import``
    One row per import record; the ``patient_id`` inside is the caller-chosen
    external identifier, so provenance filters on the payload.

Ownership is matched on the ``user_id`` column, never on payload contents; a
foreign id folds into the same ``None`` a missing one returns, so no route can
be used as a cross-tenant existence oracle.

Audit hash chain
----------------
Every access entry links to its predecessor: ``entry_hash = SHA-256(prev_hash
|| canonical-JSON(patient_id, action, purpose, timestamp))``, with a fixed
all-zero genesis. :func:`verify_audit_chain` recomputes the chain, so the
``/privacy/audit/{id}/integrity`` route reports *actual* verification — a
modified, reordered or inserted entry breaks the chain. The chain does NOT
detect truncation of the newest entries (a prefix of a valid chain is itself
valid); tail-truncation evidence needs an external anchor and is out of scope
here.

GDPR delete scope
-----------------
``delete_patient_cascade`` removes the patient row first — so the ownership
gate refuses new session/outcome writes mid-cascade — then every session and
outcome row. Adverse events are deliberately retained (pharmacovigilance
reporting obligations outlive consent), as are the audit chain (the deletion
itself must remain evidenced) and import records (account-level provenance
keyed by an external identifier, not the patient row).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from fluctara.contracts.self_tracking_study import adverse_severity_label
from fluctara.db.persistent import PersistentEngineMixin

_CHAIN_GENESIS = "0" * 64

#: Fields of a session record that may hold a patient's measured synchrony. They are kept and
#: read only under the recording account's ``PUR-BIOMETRIC`` choice (owner decision 2026-12-16).
SESSION_READINGS = ("pre_session_r_global", "post_session_r_global", "peak_r_global")

_ADVISORY_NAMESPACE = 5523541
"""PostgreSQL advisory-lock namespace ordering one account's SCIP readings and their erasure."""


def _without_readings(session: dict[str, Any]) -> dict[str, Any]:
    """Return ``session`` with its measured synchrony values left out."""
    return {**session, **dict.fromkeys(SESSION_READINGS)}


def _session_entity_id(user_id: str, session_id: str) -> str:
    """Encode the ``(user_id, session_id)`` key into one ``entity_id`` string.

    Injective because ``user_id`` (a bearer-token subject) never contains a
    colon, so the first ``:`` always delimits the owner from the session id.
    """
    return f"{user_id}:{session_id}"


def _audit_entry_hash(prev_hash: str, entry: dict[str, Any]) -> str:
    """Hash one audit entry into the chain.

    The material is the canonical JSON of the four evidential fields, prefixed
    by the predecessor's hash, so any change to an entry — or to the order of
    entries — changes every subsequent hash.
    """
    material = json.dumps(
        {key: entry.get(key) for key in ("patient_id", "action", "purpose", "timestamp")},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256((prev_hash + material).encode()).hexdigest()


def verify_audit_chain(entries: list[dict[str, Any]]) -> tuple[bool, str]:
    """Recompute an audit hash chain and report whether it is intact.

    Parameters
    ----------
    entries : list[dict[str, Any]]
        The stored audit entries, oldest first, each carrying ``prev_hash``
        and ``entry_hash`` alongside the evidential fields.

    Returns
    -------
    bool
        Whether every predecessor link and recomputed entry hash matches.
    str
        Last verified hash, or the genesis constant for an empty log.
    """
    prev = _CHAIN_GENESIS
    for entry in entries:
        if entry.get("prev_hash") != prev:
            return False, prev
        recomputed = _audit_entry_hash(prev, entry)
        if entry.get("entry_hash") != recomputed:
            return False, prev
        prev = recomputed
    return True, prev


class ORMScipCompatStore(PersistentEngineMixin):
    """Sealed, owner-scoped persistence for the SCIP clinical compat surface.

    Unique ``_engine_name`` so it never collides with other stores on the
    shared table; ``_seal_at_rest`` is enabled because every entity type
    carries PHI. Owners are immutable in this engine — no method re-points a
    row's ``user_id`` — so an owner check followed by a keyed mutation cannot
    be invalidated by a concurrent owner change (only by a delete, which the
    mutation reports as absent).
    """

    _engine_name = "scip_compat"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the account-scoped SCIP record store.

        Parameters
        ----------
        db : Session | None
            SQLAlchemy session for persistent records. With ``None``, patient
            data and audit chains live only in this store instance.
            Optional.
        """
        self._init_persistent(db)

    # -- patients --------------------------------------------------------------

    def create_patient(self, user_id: str, patient: dict[str, Any]) -> None:
        """Persist a new patient record owned by ``user_id``."""
        self._store("patient", str(patient["id"]), patient, user_id=user_id)

    def get_patient(self, user_id: str, patient_id: str) -> dict[str, Any] | None:
        """Return the caller's own patient, or ``None`` (foreign == missing)."""
        return self._load_owned("patient", patient_id, user_id)

    def update_patient(
        self, user_id: str, patient_id: str, changes: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Merge ``changes`` into the caller's patient atomically.

        Returns the post-update record, or ``None`` when the patient is
        missing or foreign — the two are indistinguishable, preserving the
        no-existence-oracle boundary.
        """
        if self.get_patient(user_id, patient_id) is None:
            return None

        def _apply(current: dict[str, Any]) -> dict[str, Any]:
            """Merge changes into the patient version read under the mutation lock."""
            current.update(changes)
            return current

        return self._mutate("patient", patient_id, _apply, user_id=user_id)

    def owned_patient_ids(self, user_id: str) -> list[str]:
        """Return the caller's patient ids, oldest first (creation order)."""
        patients = self._list_entities("patient", user_id=user_id, limit=None)
        patients.sort(key=lambda p: str(p.get("created_at") or ""))
        return [str(p["id"]) for p in patients]

    def patients_by_id(self, user_id: str) -> dict[str, dict[str, Any]]:
        """Return the caller's patients indexed by id (for cohort membership joins)."""
        patients = self._list_entities("patient", user_id=user_id, limit=None)
        return {str(p["id"]): p for p in patients}

    def patient_count(self, user_id: str) -> int:
        """Return number of patient records owned by the caller."""
        return self._count_entities("patient", user_id=user_id)

    def delete_patient_cascade(self, user_id: str, patient_id: str) -> tuple[int, int] | None:
        """GDPR-delete the caller's patient with their sessions and outcomes.

        The patient row goes first so the ownership gate refuses new
        session/outcome writes for this patient while the cascade runs. Returns
        ``(sessions_removed, outcomes_removed)``, or ``None`` when the patient
        is missing or foreign. Adverse events, the audit chain and import
        records are retained — see the module docstring for why.
        """
        if not self._delete_owned("patient", patient_id, user_id):
            return None
        sessions_removed = 0
        for session in self.sessions_for_patient(user_id, patient_id):
            entity_id = _session_entity_id(user_id, str(session["session_id"]))
            if self._delete_owned("session", entity_id, user_id):
                sessions_removed += 1
        outcomes_removed = 0
        for outcome in self.outcomes_for_patient(user_id, patient_id):
            if self._delete_owned("outcome", str(outcome["outcome_id"]), user_id):
                outcomes_removed += 1
        return sessions_removed, outcomes_removed

    # -- sessions --------------------------------------------------------------

    def record_session(self, user_id: str, session_id: str, entry: dict[str, Any]) -> None:
        """Persist a session under its composite key, owned by ``user_id``.

        Re-recording the same session id within one account overwrites (the
        original single-tenant semantics); another account's identical id maps
        to a different composite key, so cross-tenant ids never collide.
        """
        self._store("session", _session_entity_id(user_id, session_id), entry, user_id=user_id)

    def sessions_for_owner(
        self, user_id: str, *, include_readings: bool = True
    ) -> list[dict[str, Any]]:
        """Every session recorded by the caller, oldest first.

        Without ``include_readings`` (no biometric choice) the synchrony values read ``None``.
        """
        sessions = self._list_entities("session", user_id=user_id, limit=None)
        sessions.sort(key=lambda s: str(s.get("recorded_at") or ""))
        return sessions if include_readings else [_without_readings(s) for s in sessions]

    def sessions_for_patient(
        self, user_id: str, patient_id: str, *, include_readings: bool = True
    ) -> list[dict[str, Any]]:
        """List the caller's sessions for one patient oldest first, optionally with readings."""
        return [
            s
            for s in self.sessions_for_owner(user_id, include_readings=include_readings)
            if s.get("patient_id") == patient_id
        ]

    def session_count(self, user_id: str) -> int:
        """Return number of session records owned by the caller."""
        return self._count_entities("session", user_id=user_id)

    def protocol_deltas(
        self, user_id: str, protocol: str, *, include_readings: bool = True
    ) -> list[float]:
        """Within-session pre→post global-coherence changes for one protocol.

        Restricted to the caller's own sessions; a session missing either
        reading contributes nothing rather than a fabricated zero, and without
        ``include_readings`` no session has readings.
        """
        deltas: list[float] = []
        for session in self.sessions_for_owner(user_id, include_readings=include_readings):
            if session.get("protocol_type") != protocol:
                continue
            pre = session.get("pre_session_r_global")
            post = session.get("post_session_r_global")
            if pre is not None and post is not None:
                deltas.append(float(post) - float(pre))
        return deltas

    def reserve(self, user_id: str) -> None:
        """Hold the account's SCIP write reservation until the request commits or rolls back.

        Taken before the biometric choice is checked, so readings admitted under the choice
        cannot land after a withdrawal has erased the account's readings.

        Parameters
        ----------
        user_id : str
            Account whose SCIP records the caller is about to change.
        """
        assert self._db is not None
        if self._db.get_bind().dialect.name == "sqlite":
            self._begin_immediate_if_sqlite()
        else:
            self._db.execute(
                text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:subject))"),
                {"namespace": _ADVISORY_NAMESPACE, "subject": user_id},
            )

    def forget_session_readings(self, user_id: str) -> int:
        """Clear the synchrony values of every session the account recorded.

        Sessions, their protocol and settings stay; only measured values go.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.

        Returns
        -------
        int
            How many sessions held at least one reading.
        """
        self.reserve(user_id)
        cleared = 0
        for session in self.sessions_for_owner(user_id):
            if all(session.get(name) is None for name in SESSION_READINGS):
                continue
            entity_id = _session_entity_id(user_id, str(session["session_id"]))
            self._store("session", entity_id, _without_readings(session), user_id=user_id)
            cleared += 1
        return cleared

    # -- outcomes and adverse events --------------------------------------------

    def record_outcome(self, user_id: str, entry: dict[str, Any]) -> None:
        """Persist an outcome record owned by ``user_id``."""
        self._store("outcome", str(entry["outcome_id"]), entry, user_id=user_id)

    def outcomes_for_patient(self, user_id: str, patient_id: str) -> list[dict[str, Any]]:
        """Return the caller's outcome records for one patient."""
        outcomes = self._list_entities("outcome", user_id=user_id, limit=None)
        outcomes.sort(key=lambda o: str(o.get("administered_at") or ""))
        return [o for o in outcomes if o.get("patient_id") == patient_id]

    def outcomes_for_members(self, user_id: str, member_ids: list[str]) -> list[dict[str, Any]]:
        """Return the caller's outcome records across a cohort's member patients."""
        members = set(member_ids)
        outcomes = self._list_entities("outcome", user_id=user_id, limit=None)
        outcomes.sort(key=lambda o: str(o.get("administered_at") or ""))
        return [o for o in outcomes if o.get("patient_id") in members]

    def record_adverse_event(self, user_id: str, entry: dict[str, Any]) -> None:
        """Persist an adverse-event record owned by ``user_id``.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        entry : dict[str, Any]
            Fields of the adverse event to persist.

        Notes
        -----
        ``ValueError`` — If ``entry["severity"]`` is missing or not an
        ``AdverseSeverity`` label; nothing is stored.
        """
        label = adverse_severity_label(entry.get("severity"))
        self._store(
            "adverse_event", str(entry["ae_id"]), {**entry, "severity": label}, user_id=user_id
        )

    def adverse_events_for_patient(self, user_id: str, patient_id: str) -> list[dict[str, Any]]:
        """Return the caller's adverse-event records for one patient."""
        events = self._list_entities("adverse_event", user_id=user_id, limit=None)
        events.sort(key=lambda a: str(a.get("onset_datetime") or ""))
        return [a for a in events if a.get("patient_id") == patient_id]

    # -- cohorts ---------------------------------------------------------------

    def create_cohort(self, user_id: str, cohort: dict[str, Any]) -> None:
        """Persist a cohort definition owned by ``user_id``."""
        self._store("cohort", str(cohort["cohort_id"]), cohort, user_id=user_id)

    def get_cohort(self, user_id: str, cohort_id: str) -> dict[str, Any] | None:
        """Return the caller's own cohort, or ``None`` (foreign == missing)."""
        return self._load_owned("cohort", cohort_id, user_id)

    # -- jobs --------------------------------------------------------------------

    def save_job(self, user_id: str, job: dict[str, Any]) -> None:
        """Persist a job record owned by ``user_id``."""
        self._store("job", str(job["job_id"]), job, user_id=user_id)

    def get_job(self, user_id: str, job_id: str) -> dict[str, Any] | None:
        """Return the caller's own job, or ``None`` (foreign == missing)."""
        return self._load_owned("job", job_id, user_id)

    def update_job(
        self, user_id: str, job_id: str, changes: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Merge ``changes`` into the caller's job atomically (lifecycle moves)."""
        if self.get_job(user_id, job_id) is None:
            return None

        def _apply(current: dict[str, Any]) -> dict[str, Any]:
            """Apply the lifecycle changes to the job held by the mutation lock."""
            current.update(changes)
            return current

        return self._mutate("job", job_id, _apply, user_id=user_id)

    # -- audit chain -------------------------------------------------------------

    def append_audit(
        self,
        user_id: str,
        patient_id: str,
        action: str,
        timestamp: str,
        purpose: str = "operations",
    ) -> None:
        """Append one hash-chained entry to a patient's access log.

        The whole read-link-append runs under the per-key stripe lock, so
        concurrent accesses to one patient serialise and the chain never
        forks. The timestamp is supplied by the caller so the route controls
        the single time source for the wire and the chain alike.
        """

        def _append(current: dict[str, Any]) -> dict[str, Any]:
            """Link this access to the latest entry or to the genesis hash."""
            entries = current.setdefault("entries", [])
            prev = str(entries[-1]["entry_hash"]) if entries else _CHAIN_GENESIS
            entry = {
                "patient_id": patient_id,
                "action": action,
                "purpose": purpose,
                "timestamp": timestamp,
                "prev_hash": prev,
            }
            entry["entry_hash"] = _audit_entry_hash(prev, entry)
            entries.append(entry)
            return current

        self._mutate(
            "audit",
            patient_id,
            _append,
            user_id=user_id,
            create_default=lambda: {"entries": []},
        )

    def audit_entries(self, user_id: str, patient_id: str) -> list[dict[str, Any]]:
        """Return the caller's access log for one patient, oldest first."""
        row = self._load_owned("audit", patient_id, user_id)
        if row is None:
            return []
        entries: list[dict[str, Any]] = list(row.get("entries", []))
        return entries

    # -- imports ------------------------------------------------------------------

    def record_import(self, user_id: str, entry: dict[str, Any]) -> None:
        """Persist an import record owned by ``user_id``."""
        self._store("import", str(entry["import_id"]), entry, user_id=user_id)

    def imports_for_patient(self, user_id: str, patient_id: str) -> list[dict[str, Any]]:
        """Return the caller's import records for one external patient id, oldest first."""
        imports = self._list_entities("import", user_id=user_id, limit=None)
        imports.sort(key=lambda i: str(i.get("imported_at") or ""))
        return [i for i in imports if i.get("patient_id") == patient_id]


def forget_scip_session_readings(user_id: str, db: Session) -> int:
    """``PUR-BIOMETRIC`` forgetter: clear the account's SCIP session readings.

    Parameters
    ----------
    user_id : str
        Account whose choice ended.
    db : Session
        Session the withdrawal route or the rights component works in.

    Returns
    -------
    int
        How many sessions held readings that were cleared.
    """
    return ORMScipCompatStore(db).forget_session_readings(user_id)
