# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Edge Runtime Storage Records
"""Canonical authenticated metadata shared by encrypted storage operations."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from fluctara.edge_runtime.codec import canonical_json, sha256_hex
from fluctara.edge_runtime.contracts import RuntimeEventKind
from fluctara.edge_runtime.sync_contracts import EdgeEventHeader


def package_aad(sequence: int, update_sha256: str) -> bytes:
    """Bind an encrypted package to its monotonic sequence and digest."""

    return f"edge-package:{sequence}:{update_sha256}".encode()


def event_digest(
    event_id: str,
    sequence: int,
    kind: RuntimeEventKind,
    created_at: datetime,
    payload_sha256: str,
    previous_event_sha256: str | None,
) -> str:
    """Return the value-free identity of one event-chain record."""

    return sha256_hex(
        canonical_json(
            {
                "created_at": created_at.isoformat(),
                "event_id": event_id,
                "kind": kind.value,
                "payload_sha256": payload_sha256,
                "previous_event_sha256": previous_event_sha256,
                "sequence": sequence,
            }
        )
    )


def event_aad(
    event_id: str,
    sequence: int,
    kind: RuntimeEventKind,
    created_at: datetime,
    payload_sha256: str,
    previous_event_sha256: str | None,
    event_sha256: str,
) -> bytes:
    """Bind encrypted event values to their complete immutable header."""

    return canonical_json(
        {
            "created_at": created_at.isoformat(),
            "event_id": event_id,
            "event_sha256": event_sha256,
            "kind": kind.value,
            "payload_sha256": payload_sha256,
            "previous_event_sha256": previous_event_sha256,
            "sequence": sequence,
        }
    )


def event_aad_from_header(header: EdgeEventHeader) -> bytes:
    """Return authenticated encryption metadata from a validated header."""

    return event_aad(
        header.event_id,
        header.sequence,
        header.kind,
        header.created_at,
        header.payload_sha256,
        header.previous_event_sha256,
        header.event_sha256,
    )


def event_header_from_row(row: sqlite3.Row) -> EdgeEventHeader:
    """Validate one SQLite event row as a value-free public header."""

    return EdgeEventHeader(
        event_id=row["event_id"],
        sequence=row["sequence"],
        kind=row["kind"],
        created_at=row["created_at"],
        payload_sha256=row["payload_sha256"],
        previous_event_sha256=row["previous_event_sha256"],
        event_sha256=row["event_sha256"],
        acknowledged=bool(row["acknowledged"]),
        payload_deleted=bool(row["payload_deleted"]),
    )


__all__ = [
    "event_aad",
    "event_aad_from_header",
    "event_digest",
    "event_header_from_row",
    "package_aad",
]
