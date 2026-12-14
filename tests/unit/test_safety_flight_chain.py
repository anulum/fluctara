# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pure-Python safety flight-chain and sealing tests
"""Verify canonical SHA-256 flight chains, bundle sealing, expiry and erasure without daemons."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sqlite3
import struct
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.field_seal import SEALED_PAYLOAD_PREFIX, unseal
from fluctara.safety.flight_bundle_store import (
    SAFETY_FLIGHT_BUNDLE_BOUND,
    SAFETY_FLIGHT_BUNDLE_TTL_S,
)
from fluctara.safety.flight_recorder import (
    SAFETY_FLIGHT_RECORD_SCHEMA,
    canonical_flight_entry_hash,
    flight_bundle_count,
    forget_safety_flight_records,
    remember_flight_bundle,
    verify_flight_record_bundle,
)

_ENTRY_STRUCT = struct.Struct("<dBBddd")


@contextmanager
def _isolated_flight_env(
    sqlite_path: Path,
    *,
    phi_key: str | None = None,
) -> Iterator[None]:
    """Temporarily configure shared SQLite and PHI sealing environment variables."""
    keys = (
        "FLUCTARA_SHARED_COUNTERS_DB_PATH",
        "FLUCTARA_REDIS_URL",
        "FLUCTARA_PHI_ENCRYPTION_KEY",
    )
    saved = {key: os.environ.get(key) for key in keys}
    try:
        os.environ["FLUCTARA_REDIS_URL"] = ""
        os.environ["FLUCTARA_SHARED_COUNTERS_DB_PATH"] = str(sqlite_path)
        if phi_key is None:
            os.environ.pop("FLUCTARA_PHI_ENCRYPTION_KEY", None)
        else:
            os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = phi_key
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@contextmanager
def _retention_session() -> Iterator[Session]:
    """Yield an in-memory ORM session and dispose its engine deterministically."""
    engine = create_engine("sqlite://")
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _make_entry(
    ts_ms: float,
    prev: bytes,
    *,
    state: int = 1,
    reason: int = 6,
    optical: float = 0.25,
    audio: float = 0.75,
    haptic: float = 0.5,
) -> dict[str, Any]:
    """Build one canonical flight-recorder entry matching the Rust byte layout."""
    digest = canonical_flight_entry_hash(ts_ms, state, reason, optical, audio, haptic, prev)
    return {
        "ts_ms": ts_ms,
        "state": state,
        "reason": reason,
        "optical_scale": optical,
        "audio_scale": audio,
        "haptic_scale": haptic,
        "prev_hash": prev.hex(),
        "entry_hash": digest.hex(),
    }


def _make_bundle() -> dict[str, Any]:
    """Build a valid two-entry flight bundle starting at the zero genesis hash."""
    first = _make_entry(12.5, bytes(32), state=1, reason=2, optical=0.1, audio=0.8, haptic=0.4)
    second = _make_entry(
        52.5,
        bytes.fromhex(first["entry_hash"]),
        state=2,
        reason=6,
        optical=0.0,
        audio=0.5,
        haptic=0.25,
    )
    return {
        "schema": SAFETY_FLIGHT_RECORD_SCHEMA,
        "entries": [first, second],
        "window_anchor_hash": first["entry_hash"],
        "head_hash": second["entry_hash"],
    }


def test_canonical_flight_entry_hash_matches_reference_layout() -> None:
    """The entry digest matches exact little-endian struct packing followed by prev_hash."""
    prev = bytes(range(32))
    expected = hashlib.sha256(_ENTRY_STRUCT.pack(123.5, 2, 7, 0.25, 0.5, 0.75) + prev).digest()
    actual = canonical_flight_entry_hash(123.5, 2, 7, 0.25, 0.5, 0.75, prev)
    assert actual == expected
    with pytest.raises(ValueError, match="previous flight hash must be 32 bytes"):
        canonical_flight_entry_hash(123.5, 2, 7, 0.25, 0.5, 0.75, prev[:-1])
    with pytest.raises(ValueError, match="previous flight hash must be 32 bytes"):
        canonical_flight_entry_hash(123.5, 2, 7, 0.25, 0.5, 0.75, prev + b"\x00")


def test_verify_flight_record_bundle_accepts_valid_and_anchored_chains() -> None:
    """Both zero-genesis and evicted-predecessor anchored chains verify cleanly."""
    bundle = _make_bundle()
    verify_flight_record_bundle(bundle)

    evicted = _make_entry(0.0, bytes(32))
    first = _make_entry(40.0, bytes.fromhex(evicted["entry_hash"]))
    second = _make_entry(80.0, bytes.fromhex(first["entry_hash"]), state=2)
    anchored = {
        "schema": SAFETY_FLIGHT_RECORD_SCHEMA,
        "entries": [first, second],
        "window_anchor_hash": first["entry_hash"],
        "head_hash": second["entry_hash"],
        "chain_anchor_hash": first["prev_hash"],
    }
    verify_flight_record_bundle(anchored)

    verify_flight_record_bundle(
        {
            "schema": SAFETY_FLIGHT_RECORD_SCHEMA,
            "entries": [],
            "window_anchor_hash": "",
            "head_hash": "",
            "chain_anchor_hash": "",
        }
    )
    verify_flight_record_bundle(
        {
            "schema": SAFETY_FLIGHT_RECORD_SCHEMA,
            "entries": [],
            "window_anchor_hash": "00" * 32,
            "head_hash": "00" * 32,
            "chain_anchor_hash": 0,
        }
    )


def test_verify_flight_record_bundle_rejects_malformed_shapes_and_tampering() -> None:
    """Every schema, container, hash-length, chain-link and field tamper fails closed."""
    with pytest.raises(
        ValueError,
        match="flight bundle schema is not fluctara.safety-flight-record.v1",
    ):
        verify_flight_record_bundle({"schema": "wrong.v1", "entries": []})

    for bad_entries in ("abc", b"abc", 123, None):
        with pytest.raises(ValueError, match="flight bundle entries must be a list"):
            verify_flight_record_bundle(
                {"schema": SAFETY_FLIGHT_RECORD_SCHEMA, "entries": bad_entries}
            )

    with pytest.raises(ValueError, match="flight entry must be an object"):
        verify_flight_record_bundle({"schema": SAFETY_FLIGHT_RECORD_SCHEMA, "entries": [42]})

    short_prev = _make_bundle()
    short_prev["entries"][0]["prev_hash"] = "aa" * 31
    with pytest.raises(ValueError, match="previous flight hash must be 32 bytes"):
        verify_flight_record_bundle(short_prev)

    bad_chain_anchor = _make_bundle()
    bad_chain_anchor["chain_anchor_hash"] = "11" * 32
    with pytest.raises(ValueError, match="flight entry does not continue the retained chain"):
        verify_flight_record_bundle(bad_chain_anchor)

    broken_link = _make_bundle()
    broken_link["entries"][1]["prev_hash"] = "22" * 32
    with pytest.raises(ValueError, match="flight entry does not continue the retained chain"):
        verify_flight_record_bundle(broken_link)

    for field, tampered_value in (
        ("ts_ms", 999.0),
        ("state", 3),
        ("reason", 9),
        ("optical_scale", 0.99),
        ("audio_scale", 0.01),
        ("haptic_scale", 0.88),
    ):
        tampered = _make_bundle()
        tampered["entries"][1][field] = tampered_value
        with pytest.raises(
            ValueError,
            match="flight entry hash does not match the canonical bytes",
        ):
            verify_flight_record_bundle(tampered)

    bad_window = _make_bundle()
    bad_window["window_anchor_hash"] = "ff" * 32
    with pytest.raises(ValueError, match="flight bundle anchor or head does not match the entries"):
        verify_flight_record_bundle(bad_window)

    bad_head = _make_bundle()
    bad_head["head_hash"] = "ee" * 32
    with pytest.raises(ValueError, match="flight bundle anchor or head does not match the entries"):
        verify_flight_record_bundle(bad_head)

    for window_hash, head_hash in (("cd" * 32, ""), ("", "cd" * 32)):
        with pytest.raises(ValueError, match="empty flight bundle must not claim a hash"):
            verify_flight_record_bundle(
                {
                    "schema": SAFETY_FLIGHT_RECORD_SCHEMA,
                    "entries": [],
                    "window_anchor_hash": window_hash,
                    "head_hash": head_hash,
                }
            )


def test_remember_count_and_forget_persist_canonical_and_sealed_payloads(tmp_path: Path) -> None:
    """Verified exports store canonical JSON or PHI-sealed ciphertext and erase cleanly."""
    bundle = _make_bundle()
    expected_json = json.dumps(bundle, separators=(",", ":"), sort_keys=True)

    plain_db = tmp_path / "plain.sqlite"
    with _isolated_flight_env(plain_db, phi_key=None):
        remember_flight_bundle("acct-plain", bundle, now=100.0)
        assert flight_bundle_count("acct-plain", now=100.0 + SAFETY_FLIGHT_BUNDLE_TTL_S - 0.5) == 1
        assert flight_bundle_count("acct-plain", now=100.0 + SAFETY_FLIGHT_BUNDLE_TTL_S) == 0

        remember_flight_bundle("acct-plain", bundle)
        assert flight_bundle_count("acct-plain") == 1

        conn = sqlite3.connect(plain_db)
        try:
            rows = conn.execute(
                "SELECT payload FROM safety_flight_bundles WHERE user_id = ?",
                ("acct-plain",),
            ).fetchall()
        finally:
            conn.close()
        assert [row[0] for row in rows] == [expected_json]

        with _retention_session() as db:
            assert forget_safety_flight_records("acct-plain", db) == 1
            assert forget_safety_flight_records("acct-plain", db) == 0

    sealed_db = tmp_path / "sealed.sqlite"
    with _isolated_flight_env(sealed_db, phi_key="safety-flight-test-key-2026"):
        for idx in range(SAFETY_FLIGHT_BUNDLE_BOUND + 2):
            remember_flight_bundle("acct-sealed", copy.deepcopy(bundle), now=200.0 + idx)
        assert (
            flight_bundle_count("acct-sealed", now=200.0 + SAFETY_FLIGHT_BUNDLE_BOUND + 1)
            == SAFETY_FLIGHT_BUNDLE_BOUND
        )

        conn = sqlite3.connect(sealed_db)
        try:
            sealed_rows = conn.execute(
                "SELECT payload FROM safety_flight_bundles WHERE user_id = ?",
                ("acct-sealed",),
            ).fetchall()
        finally:
            conn.close()
        assert len(sealed_rows) == SAFETY_FLIGHT_BUNDLE_BOUND
        for (stored_payload,) in sealed_rows:
            assert stored_payload.startswith(SEALED_PAYLOAD_PREFIX)
            assert unseal(stored_payload) == expected_json

        with _retention_session() as db:
            assert forget_safety_flight_records("acct-sealed", db) == SAFETY_FLIGHT_BUNDLE_BOUND
            assert flight_bundle_count("acct-sealed", now=200.0 + SAFETY_FLIGHT_BUNDLE_BOUND) == 0

    with _isolated_flight_env(plain_db, phi_key=None):
        with _isolated_flight_env(sealed_db, phi_key="nested-restore-key"):
            assert os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] == "nested-restore-key"
        tampered = _make_bundle()
        tampered["entries"][0]["audio_scale"] = 0.999
        with pytest.raises(ValueError, match="canonical bytes"):
            remember_flight_bundle("acct-bad", tampered, now=50.0)
        assert flight_bundle_count("acct-bad", now=50.0) == 0
