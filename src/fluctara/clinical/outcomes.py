# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outcomes
"""Session outcome tracking and compliance summaries."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fluctara.clinical.arsis_quarantine import annotate_legacy_arsis
from fluctara.contracts.self_tracking_study import AdverseSeverity
from fluctara.platform.sqlite_paths import close_with_owner

_CREATE_OUTCOMES = """
CREATE TABLE IF NOT EXISTS outcomes (
    session_id TEXT PRIMARY KEY,
    protocol_id TEXT NOT NULL,
    duration_s REAL NOT NULL,
    evs_grade TEXT,
    evs_avg REAL DEFAULT 0.0,
    evs_peak REAL DEFAULT 0.0,
    band_powers_json TEXT DEFAULT '{}',
    hrv_json TEXT,
    adaptation_count INTEGER DEFAULT 0,
    timestamp TEXT NOT NULL,
    user_id TEXT
)
"""


@dataclass(frozen=True)
class SessionOutcome:
    """Supplied session scores and telemetry; provenance is not implied.

    Attributes
    ----------
    session_id : str
        Generated identifier of the supplied outcome row.
    protocol_id : str
        Supplied protocol identifier; no clinical-benefit classification is inferred.
    duration_s : float
        Supplied session duration in seconds.
    evs_grade : str
        Supplied EVS grade; a label alone provides no measurement provenance.
    evs_avg : float
        Supplied average EVS on the session 0–100 scale.
    evs_peak : float
        Supplied peak EVS on the session 0–100 scale.
    band_powers_avg : dict[str, Any]
        Supplied average EEG band-power mapping; units remain those of the recording source.
    hrv_metrics : dict[str, Any] | None
        Supplied HRV mapping, including rmssd in ms when present; None records no HRV.
    adaptation_count : int
        Supplied number of parameter adaptations.
    timestamp : str
        Supplied timestamp text; the tracker records UTC ISO 8601.
    """

    session_id: str
    protocol_id: str
    duration_s: float
    evs_grade: str
    evs_avg: float
    evs_peak: float
    band_powers_avg: dict[str, Any] = field(default_factory=dict)
    hrv_metrics: dict[str, Any] | None = None
    adaptation_count: int = 0
    timestamp: str = ""


def _row_to_outcome(row: sqlite3.Row) -> SessionOutcome:
    return SessionOutcome(
        session_id=row["session_id"],
        protocol_id=row["protocol_id"],
        duration_s=row["duration_s"],
        evs_grade=row["evs_grade"] or "F",
        evs_avg=row["evs_avg"] or 0.0,
        evs_peak=row["evs_peak"] or 0.0,
        band_powers_avg=json.loads(row["band_powers_json"]) if row["band_powers_json"] else {},
        hrv_metrics=json.loads(row["hrv_json"]) if row["hrv_json"] else None,
        adaptation_count=row["adaptation_count"],
        timestamp=row["timestamp"],
    )


class OutcomeTracker:
    """Store supplied outcomes and exclude separately annotated ARSIS fabrications.

    Unannotated historical rows have no verified measurement provenance. The
    exclusion is a known-defect correction, not clinical validation of the rest.
    """

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the outcome store and annotate known legacy ARSIS links additively.

        Parameters
        ----------
        db_path : str | Path
            SQLite file path, or :memory: for a process-local database. Opens existing sibling
            ARSIS profiles read-only to annotate exact legacy links; restart after restoration.
        """
        self._closed = False
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        close_with_owner(self, self._conn)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_OUTCOMES)
        self._migrate_user_id()
        annotate_legacy_arsis(self._conn, db_path)
        self._conn.commit()

    def _migrate_user_id(self) -> None:
        """Add the ``user_id`` owner column to a pre-existing table.

        Legacy rows written before ownership existed keep a NULL owner and
        so are matched by no authenticated caller — they fail closed
        (invisible) rather than leaking.
        """
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(outcomes)")}
        if "user_id" not in columns:
            self._conn.execute("ALTER TABLE outcomes ADD COLUMN user_id TEXT")

    def record(
        self,
        protocol_id: str,
        duration_s: float,
        evs_grade: str = "F",
        evs_avg: float = 0.0,
        evs_peak: float = 0.0,
        band_powers_avg: dict[str, Any] | None = None,
        hrv_metrics: dict[str, Any] | None = None,
        adaptation_count: int = 0,
        user_id: str | None = None,
    ) -> SessionOutcome:
        """Persist supplied outcome fields without asserting their measurement origin.

        Parameters
        ----------
        protocol_id : str
            Supplied protocol identifier; no clinical-benefit classification is inferred.
        duration_s : float
            Supplied session duration in seconds.
        evs_grade : str
            Supplied EVS grade, default F; a label alone provides no measurement provenance.
        evs_avg : float
            Supplied average EVS on the session 0–100 scale, default zero.
        evs_peak : float
            Supplied peak EVS on the session 0–100 scale, default zero.
        band_powers_avg : dict[str, Any] | None
            Supplied average EEG band-power mapping; units remain those of the recording
            source.
        hrv_metrics : dict[str, Any] | None
            Supplied HRV mapping, including rmssd in ms when present; None records no HRV.
        adaptation_count : int
            Supplied number of parameter adaptations.
        user_id : str | None
            Owner written into this outcome row; None writes a legacy NULL owner.

        Returns
        -------
        SessionOutcome
            Newly persisted supplied outcome with generated id and UTC timestamp. No input
            is qualified as a measured clinical outcome.

        Notes
        -----
        ``sqlite3.Error`` — SQLite cannot complete the requested read or write.
        """
        sid = uuid.uuid4().hex[:16]
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            "INSERT INTO outcomes "
            "(session_id, protocol_id, duration_s, evs_grade, evs_avg, evs_peak, "
            "band_powers_json, hrv_json, adaptation_count, timestamp, user_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                sid,
                protocol_id,
                duration_s,
                evs_grade,
                evs_avg,
                evs_peak,
                json.dumps(band_powers_avg or {}),
                json.dumps(hrv_metrics) if hrv_metrics else None,
                adaptation_count,
                now,
                user_id,
            ),
        )
        self._conn.commit()
        result = self.get(sid)
        assert result is not None  # just inserted
        return result

    def get(self, session_id: str, user_id: str | None = None) -> SessionOutcome | None:
        """Read an available outcome, excluding known synthetic legacy ARSIS rows.

        Parameters
        ----------
        session_id : str
            Stored outcome identifier to look up; synthetic annotations make it unavailable.
        user_id : str | None
            Owner filter; None reads all unannotated rows in this direct API. Authenticated
            HTTP routes pass their caller explicitly.

        Returns
        -------
        SessionOutcome | None
            Unannotated matching supplied outcome, or None if absent, owned by another
            selected user or marked synthetic.

        Notes
        -----
        ``sqlite3.Error`` — SQLite cannot complete the requested read or write.
        """
        if user_id is None:
            row = self._conn.execute(
                "SELECT * FROM outcomes WHERE session_id = ? "
                "AND session_id NOT IN (SELECT session_id FROM arsis_synthetic_outcomes)",
                (session_id,),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT * FROM outcomes WHERE session_id = ? AND user_id = ? "
                "AND session_id NOT IN (SELECT session_id FROM arsis_synthetic_outcomes)",
                (session_id, user_id),
            ).fetchone()
        return _row_to_outcome(row) if row else None

    def list_recent(self, limit: int = 20, user_id: str | None = None) -> list[SessionOutcome]:
        """List available supplied outcomes, excluding known ARSIS fabrications.

        Parameters
        ----------
        limit : int
            SQL row limit for the newest records; this direct API does not validate the
            limit.
        user_id : str | None
            Owner filter; None reads all unannotated rows in this direct API. Authenticated
            HTTP routes pass their caller explicitly.

        Returns
        -------
        list[SessionOutcome]
            Newest unannotated outcomes by descending timestamp then insertion row id, up to
            the SQL row limit.

        Notes
        -----
        ``sqlite3.Error`` — SQLite cannot complete the requested read or write.
        """
        if user_id is None:
            rows = self._conn.execute(
                "SELECT * FROM outcomes "
                "WHERE session_id NOT IN (SELECT session_id FROM arsis_synthetic_outcomes) "
                "ORDER BY timestamp DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM outcomes WHERE user_id = ? "
                "AND session_id NOT IN (SELECT session_id FROM arsis_synthetic_outcomes) "
                "ORDER BY timestamp DESC, rowid DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [_row_to_outcome(r) for r in rows]

    def compliance_summary(self, user_id: str | None = None) -> dict[str, Any]:
        """Aggregate supplied outcomes after excluding known ARSIS fabrications.

        Parameters
        ----------
        user_id : str | None
            Owner filter; None reads all unannotated rows in this direct API. Authenticated
            HTTP routes pass their caller explicitly.

        Returns
        -------
        dict[str, Any]
            Unannotated session count, mean duration in seconds, mean supplied EVS and grade
            counts. An empty set returns zero counts/means; remaining rows are not thereby
            validated.

        Notes
        -----
        ``sqlite3.Error`` — SQLite cannot complete the requested read or write.
        """
        if user_id is None:
            rows = self._conn.execute(
                "SELECT * FROM outcomes "
                "WHERE session_id NOT IN (SELECT session_id FROM arsis_synthetic_outcomes) "
                "ORDER BY timestamp DESC"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM outcomes WHERE user_id = ? "
                "AND session_id NOT IN (SELECT session_id FROM arsis_synthetic_outcomes) "
                "ORDER BY timestamp DESC",
                (user_id,),
            ).fetchall()
        if not rows:
            return {
                "total_sessions": 0,
                "avg_duration": 0.0,
                "avg_evs": 0.0,
                "grade_distribution": {},
            }
        outcomes = [_row_to_outcome(r) for r in rows]
        total = len(outcomes)
        avg_dur = sum(o.duration_s for o in outcomes) / total
        avg_evs = sum(o.evs_avg for o in outcomes) / total
        grades: dict[str, int] = {}
        for o in outcomes:
            grades[o.evs_grade] = grades.get(o.evs_grade, 0) + 1
        return {
            "total_sessions": total,
            "avg_duration": round(avg_dur, 1),
            "avg_evs": round(avg_evs, 1),
            "grade_distribution": grades,
        }

    def forget_biometrics(self, user_id: str) -> int:
        """Reset the readings of ``user_id``'s outcomes to the no-data values; returns how many.

        EVS grade, average and peak are computed from EEG, and the band powers and HRV metrics
        are readings, so they return to what an outcome recorded without them holds (grade
        ``F``, zeros, no bands, no HRV). The protocol, duration, adaptation count and time
        stay.
        """
        cursor = self._conn.execute(
            "UPDATE outcomes SET evs_grade = 'F', evs_avg = 0.0, evs_peak = 0.0, "
            "band_powers_json = '{}', hrv_json = NULL WHERE user_id = ? AND ("
            "COALESCE(evs_grade, 'F') != 'F' OR COALESCE(evs_avg, 0.0) != 0.0 OR "
            "COALESCE(evs_peak, 0.0) != 0.0 OR COALESCE(band_powers_json, '{}') != '{}' OR "
            "hrv_json IS NOT NULL)",
            (user_id,),
        )
        self._conn.commit()
        return cursor.rowcount

    def export_subject(self, user_id: str) -> list[dict[str, Any]]:
        """Every outcome ``user_id`` recorded, oldest first, for an access or portability export.

        Rows annotated as legacy ARSIS fabrications are included too (they are the subject's
        data) and say so in ``legacy_arsis_annotation``.
        """
        annotated = {
            str(row["session_id"])
            for row in self._conn.execute(
                "SELECT session_id FROM arsis_synthetic_outcomes WHERE user_id = ?", (user_id,)
            )
        }
        rows = self._conn.execute(
            "SELECT * FROM outcomes WHERE user_id = ? ORDER BY timestamp, rowid", (user_id,)
        ).fetchall()
        return [
            {
                **self.to_dict(_row_to_outcome(row)),
                "legacy_arsis_annotation": row["session_id"] in annotated,
            }
            for row in rows
        ]

    def erase_subject(self, user_id: str) -> int:
        """Delete ``user_id``'s outcomes and their legacy-ARSIS annotations; returns how many rows.

        Account erasure uses this (since 2026-11-24). Before, only the readings were reset by
        :meth:`forget_biometrics`, so each row's protocol, duration and time stayed.
        """
        with self._conn:
            annotations = self._conn.execute(
                "DELETE FROM arsis_synthetic_outcomes WHERE user_id = ?", (user_id,)
            ).rowcount
            outcomes = self._conn.execute(
                "DELETE FROM outcomes WHERE user_id = ?", (user_id,)
            ).rowcount
        return outcomes + annotations

    def to_dict(self, outcome: SessionOutcome) -> dict[str, Any]:
        """Serialise supplied outcome fields without qualifying them as measurements.

        Parameters
        ----------
        outcome : SessionOutcome
            Supplied outcome record to export; no measurement qualification is added.

        Returns
        -------
        dict[str, Any]
            Dataclass fields copied into a dictionary. Timestamp text and supplied telemetry
            are retained; SQL user_id is not a SessionOutcome field.
        """
        return asdict(outcome)

    def is_closed(self) -> bool:
        """Return whether :meth:`close` has released this store's connection."""
        return self._closed

    def close(self) -> None:
        """Release the outcome store's SQLite connection."""
        self._closed = True
        self._conn.close()


# --- Adverse Event Tracking (clinical safety) ---

_CREATE_ADVERSE_EVENTS = """
CREATE TABLE IF NOT EXISTS adverse_events (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    symptom TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'mild',
    timestamp TEXT NOT NULL,
    notes TEXT
)
"""


@dataclass(frozen=True)
class AdverseEvent:
    """A reported symptom and severity associated with an optional session.

    Attributes
    ----------
    id : str
        Generated report identifier.
    session_id : str | None
        Stored outcome or optional reported-event session identifier.
    symptom : str
        Caller-reported symptom text; no diagnosis is performed.
    severity : str
        Persisted severity label; tracker writes mild for unsupported labels.
    timestamp : str
        Supplied timestamp text; the tracker records UTC ISO 8601.
    notes : str | None
        Optional caller-reported context retained with the event.
    """

    id: str
    session_id: str | None
    symptom: str
    severity: str  # mild, moderate, severe
    timestamp: str
    notes: str | None = None


class AdverseEventTracker:
    """Store caller-reported symptoms and severity without diagnosing causality.

    Attributes
    ----------
    VALID_SEVERITIES
        Accepted adverse event severity labels.
    """

    #: The product's reported-severity labels (``AdverseSeverity``), least to most severe.
    VALID_SEVERITIES = tuple(level.value for level in AdverseSeverity)

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the reported adverse-event store.

        Parameters
        ----------
        db_path : str | Path
            SQLite file path, or :memory: for a process-local database.
        """
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        close_with_owner(self, self._conn)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(_CREATE_ADVERSE_EVENTS)
        self._conn.commit()

    def record(
        self,
        symptom: str,
        severity: str,
        session_id: str | None = None,
        notes: str | None = None,
    ) -> AdverseEvent:
        """Persist a reported symptom with its severity exactly as reported.

        Parameters
        ----------
        symptom : str
            Caller-reported symptom text; no diagnosis is performed.
        severity : str
            One of :attr:`VALID_SEVERITIES`. There is no default and no mapping: an
            omitted or unknown label is refused rather than recorded as a milder one.
        session_id : str | None
            Optional caller-supplied session association; omission retains None.
        notes : str | None
            Optional caller-reported context retained with the event.

        Returns
        -------
        AdverseEvent
            Persisted caller-reported symptom with generated id and UTC timestamp; the
            severity is the reporter's label, not a diagnosis.

        Raises
        ------
        ValueError
            If ``severity`` is not one of :attr:`VALID_SEVERITIES`.

        Notes
        -----
        ``sqlite3.Error`` — SQLite cannot complete the requested read or write.
        """
        if severity not in self.VALID_SEVERITIES:
            raise ValueError(
                f"severity must be one of {', '.join(self.VALID_SEVERITIES)}; got {severity!r}"
            )
        ae_id = uuid.uuid4().hex[:16]
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            "INSERT INTO adverse_events (id, session_id, symptom, severity, timestamp, notes) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (ae_id, session_id, symptom, severity, now, notes),
        )
        self._conn.commit()
        return AdverseEvent(
            id=ae_id,
            session_id=session_id,
            symptom=symptom,
            severity=severity,
            timestamp=now,
            notes=notes,
        )

    def list_recent(self, limit: int = 50) -> list[AdverseEvent]:
        """List the latest reported adverse events.

        Parameters
        ----------
        limit : int
            SQL row limit for the newest records; this direct API does not validate the
            limit.

        Returns
        -------
        list[AdverseEvent]
            Newest reported events by descending stored timestamp, up to the SQL row limit.

        Notes
        -----
        ``sqlite3.Error`` — SQLite cannot complete the requested read or write.
        """
        rows = self._conn.execute(
            "SELECT * FROM adverse_events ORDER BY timestamp DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            AdverseEvent(
                id=r["id"],
                session_id=r["session_id"],
                symptom=r["symptom"],
                severity=r["severity"],
                timestamp=r["timestamp"],
                notes=r["notes"],
            )
            for r in rows
        ]

    def rate(self, last_n_sessions: int = 50) -> dict[str, Any]:
        """Compute adverse event rate and severity distribution."""
        events = self.list_recent(last_n_sessions)
        if not events:
            return {"total": 0, "rate_pct": 0.0, "by_symptom": {}, "by_severity": {}}

        by_symptom: dict[str, int] = {}
        by_severity: dict[str, int] = {}
        for e in events:
            by_symptom[e.symptom] = by_symptom.get(e.symptom, 0) + 1
            by_severity[e.severity] = by_severity.get(e.severity, 0) + 1

        return {
            "total": len(events),
            "rate_pct": round(100.0 * len(events) / max(last_n_sessions, 1), 1),
            "by_symptom": by_symptom,
            "by_severity": by_severity,
        }

    def close(self) -> None:
        """Release the reported-event store's SQLite connection."""
        self._conn.close()
