# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Minimised proof of consent decisions kept after an erasure
"""Keep a minimised proof of each consent decision after an erasure (``RET-CONSENT-PROOF``).

Owner decision 2026-12-03 (blocked rows, batch 1, #5): an erasure deletes the consent records
with everything else, but keeps, for accountability (GDPR Art. 7(1)), a proof of each consent
decision. A proof holds the keyed account hash the rights journal already uses for tombstones,
the component that held the record, the purpose, the notice version, whether consent was given,
and the decision and withdrawal times. It holds no e-mail address, IP address, user agent,
region or free text. Three calendar years after the erasure the proof is deleted.

The rights journal owns the table and its connection;
:class:`fluctara.privacy.rights.RightsJobStore` calls the functions here under its lock. The
coordinator captures the proofs from every component before any component deletes, so a
component's own erasure never races the capture.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

#: How long a proof outlives the erasure that kept it, in calendar years.
CONSENT_PROOF_YEARS = 3

#: Values that are already codes and may be stored as they are: purposes, notice versions and
#: consent-text hashes. Anything else is stored only as a digest, so no free text survives.
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")

CONSENT_PROOF_DDL = """
CREATE TABLE IF NOT EXISTS rights_consent_proofs (
    proof_id TEXT PRIMARY KEY,
    subject_ref TEXT NOT NULL,
    component_id TEXT NOT NULL,
    purpose_id TEXT NOT NULL,
    notice_version TEXT NOT NULL,
    granted INTEGER NOT NULL,
    decided_at TEXT NOT NULL,
    withdrawn_at TEXT,
    source_job_id TEXT NOT NULL,
    retained_until TEXT NOT NULL,
    UNIQUE(subject_ref, component_id, purpose_id, notice_version, granted, decided_at)
);
CREATE INDEX IF NOT EXISTS idx_rights_consent_proofs_retained_until
    ON rights_consent_proofs(retained_until);
"""


@dataclass(frozen=True)
class ConsentProof:
    """One consent decision as a component held it, reduced to what the proof may keep.

    Attributes
    ----------
    component_id : str
        The rights component whose store held the decision, for example ``CMP-MAIL``.
    purpose_id : str
        The purpose consented to or refused.
    notice_version : str
        The notice or consent-text version the decision was made under.
    granted : bool
        Whether consent was given.
    decided_at : str
        When the decision was made, as an ISO 8601 time.
    withdrawn_at : str or None
        When a given consent was withdrawn, if it was.
    """

    component_id: str
    purpose_id: str
    notice_version: str
    granted: bool
    decided_at: str
    withdrawn_at: str | None = None


def datacollection_proof(data: Mapping[str, object]) -> ConsentProof:
    """Reduce one data-collection consent entity to its proof.

    The data-collection store keeps two kinds of consent in sealed ``GenericStore`` rows: a
    purpose-bound grant (``purpose``, with the requester's IP address, which is not kept) and a
    study-scoped consent (``study_id``, ``scope`` and ``version``).

    Parameters
    ----------
    data : Mapping[str, object]
        The unsealed entity.

    Returns
    -------
    ConsentProof
        The proof, attributed to ``CMP-GENERIC``, the component that erases these rows.
    """
    if data.get("purpose"):
        purpose: object = data["purpose"]
    else:
        purpose = f"study:{data.get('study_id', '')}:{data.get('scope', '')}"
    return ConsentProof(
        component_id="CMP-GENERIC",
        purpose_id=as_code(purpose, missing="purpose.unknown"),
        notice_version=as_code(data.get("version"), missing="notice.unversioned"),
        granted=bool(data.get("granted")),
        decided_at=as_time(data.get("granted_at")) or "time.unknown",
        withdrawn_at=as_time(data.get("revoked_at")),
    )


def as_code(value: object, *, missing: str) -> str:
    """Return ``value`` as a storable code, or a digest of it when it is not one.

    Parameters
    ----------
    value : object
        A purpose, notice version or similar identifier read from a component's record.
    missing : str
        The code to store when ``value`` is empty or absent.

    Returns
    -------
    str
        ``value`` itself when it is a short code, otherwise ``sha256:`` and the first 32
        hexadecimal digits of its SHA-256 digest, so no free text reaches the proof.
    """
    text = "" if value is None else str(value).strip()
    if not text:
        return missing
    if _CODE.fullmatch(text):
        return text
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def as_time(value: object) -> str | None:
    """Return a decision time as an ISO 8601 UTC string, or ``None`` when absent.

    Parameters
    ----------
    value : object
        A :class:`datetime.datetime` or an ISO 8601 string from a component's record.

    Returns
    -------
    str or None
        The time in UTC; ``None`` for an empty value and for anything that is not a time, so
        free text never passes as a time and a malformed record cannot stall an erasure.
    """
    if value is None or value == "":
        return None
    try:
        moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat()


def retained_until(erased_at: datetime) -> str:
    """Return the moment a proof kept at ``erased_at`` is deleted.

    Parameters
    ----------
    erased_at : datetime.datetime
        The time of the erasure that kept the proof.

    Returns
    -------
    str
        ``erased_at`` plus :data:`CONSENT_PROOF_YEARS` calendar years, in UTC. A 29 February
        maps to 28 February in a common year.
    """
    moment = erased_at.astimezone(UTC)
    year = moment.year + CONSENT_PROOF_YEARS
    try:
        later = moment.replace(year=year)
    except ValueError:
        later = moment.replace(year=year, day=28)
    return later.isoformat()


def insert_proofs(
    conn: sqlite3.Connection,
    subject_ref: str,
    source_job_id: str,
    erased_at: datetime,
    proofs: Iterable[ConsentProof],
) -> int:
    """Store each proof once; a repeated capture of the same decision is ignored.

    Parameters
    ----------
    conn : sqlite3.Connection
        The rights journal's connection, inside the caller's transaction.
    subject_ref : str
        The keyed account hash.
    source_job_id : str
        The erasure job that captured the proofs.
    erased_at : datetime.datetime
        The capture time, from which the retention period runs.
    proofs : Iterable[ConsentProof]
        The decisions to keep.

    Returns
    -------
    int
        How many proofs were newly stored.
    """
    until = retained_until(erased_at)
    stored = 0
    for proof in proofs:
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO rights_consent_proofs(
                proof_id, subject_ref, component_id, purpose_id, notice_version, granted,
                decided_at, withdrawn_at, source_job_id, retained_until
            ) VALUES(?,?,?,?,?,?,?,?,?,?)
            """,
            (
                f"consent-proof-{uuid.uuid4().hex}",
                subject_ref,
                as_code(proof.component_id, missing="component.unknown"),
                as_code(proof.purpose_id, missing="purpose.unknown"),
                as_code(proof.notice_version, missing="notice.unversioned"),
                1 if proof.granted else 0,
                as_time(proof.decided_at) or "time.unknown",
                as_time(proof.withdrawn_at),
                source_job_id,
                until,
            ),
        )
        stored += cursor.rowcount
    return stored


def delete_expired(conn: sqlite3.Connection, now: datetime) -> int:
    """Delete every proof whose retention period has ended.

    Parameters
    ----------
    conn : sqlite3.Connection
        The rights journal's connection, inside the caller's transaction.
    now : datetime.datetime
        The current time.

    Returns
    -------
    int
        How many proofs were deleted.
    """
    cursor = conn.execute(
        "DELETE FROM rights_consent_proofs WHERE retained_until <= ?",
        (now.astimezone(UTC).isoformat(),),
    )
    return int(cursor.rowcount or 0)


def proofs_for(conn: sqlite3.Connection, subject_ref: str) -> list[dict[str, object]]:
    """Return the proofs kept for one keyed account hash, oldest decision first.

    Parameters
    ----------
    conn : sqlite3.Connection
        The rights journal's connection.
    subject_ref : str
        The keyed account hash.

    Returns
    -------
    list[dict[str, object]]
        Each proof's stored columns except its internal id.
    """
    rows = conn.execute(
        """
        SELECT component_id, purpose_id, notice_version, granted, decided_at, withdrawn_at,
               source_job_id, retained_until
        FROM rights_consent_proofs WHERE subject_ref=?
        ORDER BY decided_at, component_id, purpose_id
        """,
        (subject_ref,),
    ).fetchall()
    keys = (
        "component_id",
        "purpose_id",
        "notice_version",
        "granted",
        "decided_at",
        "withdrawn_at",
        "source_job_id",
        "retained_until",
    )
    return [
        {key: (bool(row[i]) if key == "granted" else row[i]) for i, key in enumerate(keys)}
        for row in rows
    ]
