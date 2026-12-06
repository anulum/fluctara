# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Safety flight-recorder bundle
"""Canonical flight-recorder hash and the account's sealed export.

The byte layout matches ``canonical_flight_entry_hash`` in
``fluctara-closedloop``: little-endian ``f64`` timestamp, state byte, reason
byte, three little-endian ``f64`` scales, then the previous 32-byte hash.
"""

from __future__ import annotations

import hashlib
import json
import struct
import time
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.field_seal import phi_seal_enabled, seal
from fluctara.safety.flight_bundle_store import (
    open_flight_bundle_store,
    release_flight_bundle_store,
)

SAFETY_FLIGHT_RECORD_SCHEMA = "fluctara.safety-flight-record.v1"
_ENTRY = struct.Struct("<dBBddd")


def canonical_flight_entry_hash(
    ts_ms: float,
    state: int,
    reason: int,
    optical: float,
    audio: float,
    haptic: float,
    prev_hash: bytes,
) -> bytes:
    """Return the SHA-256 of one flight entry."""
    if len(prev_hash) != 32:
        raise ValueError("previous flight hash must be 32 bytes")
    payload = _ENTRY.pack(ts_ms, state, reason, optical, audio, haptic) + prev_hash
    return hashlib.sha256(payload).digest()


def verify_flight_record_bundle(bundle: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the bundle is not the worklet's chain."""
    if bundle.get("schema") != SAFETY_FLIGHT_RECORD_SCHEMA:
        raise ValueError("flight bundle schema is not fluctara.safety-flight-record.v1")
    entries = bundle.get("entries")
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise ValueError("flight bundle entries must be a list")
    # A steady-state window opens on the hash of an evicted entry. That first
    # prev_hash is not required to be zero. Later entries must continue it.
    # ``chain_anchor_hash``, when present, is that opening predecessor.
    previous: bytes | None = None
    anchor_text = bundle.get("chain_anchor_hash")
    anchor = bytes.fromhex(anchor_text) if isinstance(anchor_text, str) and anchor_text else None
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("flight entry must be an object")
        prev = bytes.fromhex(str(entry["prev_hash"]))
        digest = bytes.fromhex(str(entry["entry_hash"]))
        if len(prev) != 32:
            raise ValueError("previous flight hash must be 32 bytes")
        if previous is None:
            if anchor is not None and prev != anchor:
                raise ValueError("flight entry does not continue the retained chain")
        elif prev != previous:
            raise ValueError("flight entry does not continue the retained chain")
        expected = canonical_flight_entry_hash(
            float(entry["ts_ms"]),
            int(entry["state"]),
            int(entry["reason"]),
            float(entry["optical_scale"]),
            float(entry["audio_scale"]),
            float(entry["haptic_scale"]),
            prev,
        )
        if expected != digest:
            raise ValueError("flight entry hash does not match the canonical bytes")
        previous = digest
    window_anchor = str(bundle.get("window_anchor_hash", ""))
    head = str(bundle.get("head_hash", ""))
    if entries:
        if window_anchor != str(entries[0]["entry_hash"]) or head != str(entries[-1]["entry_hash"]):
            raise ValueError("flight bundle anchor or head does not match the entries")
    elif window_anchor not in ("", "00" * 32) or head not in ("", "00" * 32):
        raise ValueError("empty flight bundle must not claim a hash")


def remember_flight_bundle(
    user_id: str,
    bundle: Mapping[str, Any],
    *,
    now: float | None = None,
) -> None:
    """Keep a verified export for ``user_id``. This is the sealed copy of the worklet ring.

    The copy is written to the shared cross-worker store. ``now`` is the store
    clock, so a test can expire a row without sleeping.
    """
    verify_flight_record_bundle(bundle)
    payload = json.dumps(bundle, separators=(",", ":"), sort_keys=True)
    stored = seal(payload) if phi_seal_enabled() else payload
    stamp = time.time() if now is None else now
    target = open_flight_bundle_store()
    try:
        target.append(user_id, stored, stamp)
    finally:
        release_flight_bundle_store(target)


def flight_bundle_count(user_id: str, *, now: float | None = None) -> int:
    """How many sealed exports ``user_id`` has. The live ring is not in this count."""
    stamp = time.time() if now is None else now
    target = open_flight_bundle_store()
    try:
        return target.count(user_id, stamp)
    finally:
        release_flight_bundle_store(target)


def forget_safety_flight_records(user_id: str, db: Session) -> int:
    """Delete the sealed exports for ``user_id`` from the shared store.

    The live ring is the worklet engine. The client erases that ring with the
    same session that recorded it. This deletes the exported copy on every
    worker that uses the shared store. ``db`` is the retention-hook session and
    is not the flight store.
    """
    del db
    target = open_flight_bundle_store()
    try:
        return target.forget(user_id)
    finally:
        release_flight_bundle_store(target)
