# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Safety flight-recorder tests
"""The exported worklet chain verifies, and erasure removes that same export."""

from __future__ import annotations

import copy
import json
import socket
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.safety.flight_bundle_store import (
    SAFETY_FLIGHT_BUNDLE_BOUND,
    SAFETY_FLIGHT_BUNDLE_TTL_S,
    MemoryFlightBundleStore,
    RedisFlightBundleStore,
    SqliteFlightBundleStore,
    open_flight_bundle_store,
    release_flight_bundle_store,
)
from fluctara.safety.flight_recorder import (
    canonical_flight_entry_hash,
    flight_bundle_count,
    forget_safety_flight_records,
    remember_flight_bundle,
    verify_flight_record_bundle,
)


def _entry(ts_ms: float, prev: bytes, *, state: int = 1) -> dict[str, Any]:
    optical = 0.0
    audio = 1.0
    haptic = 1.0
    digest = canonical_flight_entry_hash(ts_ms, state, 6, optical, audio, haptic, prev)
    return {
        "ts_ms": ts_ms,
        "state": state,
        "reason": 6,
        "optical_scale": optical,
        "audio_scale": audio,
        "haptic_scale": haptic,
        "prev_hash": prev.hex(),
        "entry_hash": digest.hex(),
    }


def _bundle() -> dict[str, Any]:
    first = _entry(0.0, bytes(32))
    second = _entry(40.0, bytes.fromhex(first["entry_hash"]), state=1)
    return {
        "schema": "fluctara.safety-flight-record.v1",
        "entries": [first, second],
        "window_anchor_hash": first["entry_hash"],
        "head_hash": second["entry_hash"],
    }


def _retention_session() -> Session:
    """A real session. Erasure does not read it; the shared flight store does."""
    return Session(create_engine("sqlite://"))


def test_verified_export_is_what_erasure_removes() -> None:
    """Erasure removes the export that verification accepted."""
    bundle = _bundle()
    verify_flight_record_bundle(bundle)
    remember_flight_bundle("account-safety", bundle)
    assert forget_safety_flight_records("account-safety", _retention_session()) == 1
    assert forget_safety_flight_records("account-safety", _retention_session()) == 0


def test_a_steady_state_window_may_open_on_a_nonzero_predecessor() -> None:
    """A window may begin on the hash of an entry that has already left it."""
    evicted = _entry(0.0, bytes(32))
    first = _entry(40.0, bytes.fromhex(evicted["entry_hash"]))
    second = _entry(80.0, bytes.fromhex(first["entry_hash"]))
    bundle = {
        "schema": "fluctara.safety-flight-record.v1",
        "entries": [first, second],
        "window_anchor_hash": first["entry_hash"],
        "head_hash": second["entry_hash"],
        "chain_anchor_hash": first["prev_hash"],
    }
    verify_flight_record_bundle(bundle)
    remember_flight_bundle("window-safety", bundle)
    assert forget_safety_flight_records("window-safety", _retention_session()) == 1

    broken = copy.deepcopy(bundle)
    broken["entries"][1]["prev_hash"] = "00" * 32
    with pytest.raises(ValueError, match="retained chain"):
        verify_flight_record_bundle(broken)

    mismatched = copy.deepcopy(bundle)
    mismatched["chain_anchor_hash"] = "11" * 32
    with pytest.raises(ValueError, match="retained chain"):
        verify_flight_record_bundle(mismatched)


def test_a_bundle_expires_with_the_flight_window_and_stays_bounded() -> None:
    """A stored export lasts one flight window and an account keeps at most eight."""
    bundle = _bundle()
    remember_flight_bundle("ttl-safety", bundle, now=0.0)
    assert flight_bundle_count("ttl-safety", now=SAFETY_FLIGHT_BUNDLE_TTL_S - 0.1) == 1
    assert flight_bundle_count("ttl-safety", now=SAFETY_FLIGHT_BUNDLE_TTL_S) == 0
    for index in range(SAFETY_FLIGHT_BUNDLE_BOUND + 1):
        remember_flight_bundle("bound-safety", bundle, now=10.0 + index)
    assert flight_bundle_count("bound-safety", now=10.0 + SAFETY_FLIGHT_BUNDLE_BOUND) == (
        SAFETY_FLIGHT_BUNDLE_BOUND
    )
    assert (
        forget_safety_flight_records("bound-safety", _retention_session())
        == SAFETY_FLIGHT_BUNDLE_BOUND
    )


def test_two_store_connections_see_one_bundle_and_one_erasure(tmp_path: Path) -> None:
    """Two connections to the shared store see one append and one erasure."""
    path = tmp_path / "shared.sqlite"
    payload = json.dumps(_bundle(), separators=(",", ":"), sort_keys=True)
    first = SqliteFlightBundleStore(path)
    second = SqliteFlightBundleStore(path)
    try:
        assert first.append("shared-safety", payload, 5.0) == 1
        assert second.count("shared-safety", 5.0) == 1
        assert second.forget("shared-safety") == 1
        assert first.count("shared-safety", 5.0) == 0
    finally:
        first.close()
        second.close()


def test_a_tampered_scale_is_rejected() -> None:
    """A scale that does not match the entry hash is refused."""
    bundle = _bundle()
    forged = copy.deepcopy(bundle)
    forged["entries"][1]["audio_scale"] = 0.0
    with pytest.raises(ValueError, match="canonical bytes"):
        verify_flight_record_bundle(forged)


def test_flight_chain_rejects_a_broken_bundle() -> None:
    """Each refused bundle shape names the rule it broke."""
    with pytest.raises(ValueError, match="32 bytes"):
        canonical_flight_entry_hash(0.0, 1, 6, 0.0, 1.0, 1.0, b"short")
    with pytest.raises(ValueError, match="schema"):
        verify_flight_record_bundle({"schema": "other", "entries": []})
    with pytest.raises(ValueError, match="must be a list"):
        verify_flight_record_bundle(
            {"schema": "fluctara.safety-flight-record.v1", "entries": "nope"}
        )
    with pytest.raises(ValueError, match="must be an object"):
        verify_flight_record_bundle(
            {"schema": "fluctara.safety-flight-record.v1", "entries": [1]},
        )
    short = _bundle()
    short["entries"][0]["prev_hash"] = "aa"
    with pytest.raises(ValueError, match="32 bytes"):
        verify_flight_record_bundle(short)
    anchored = _bundle()
    anchored["chain_anchor_hash"] = "ab" * 32
    with pytest.raises(ValueError, match="retained chain"):
        verify_flight_record_bundle(anchored)
    empty = {
        "schema": "fluctara.safety-flight-record.v1",
        "entries": [],
        "window_anchor_hash": "cd" * 32,
        "head_hash": "",
    }
    with pytest.raises(ValueError, match="must not claim a hash"):
        verify_flight_record_bundle(empty)
    verify_flight_record_bundle(
        {
            "schema": "fluctara.safety-flight-record.v1",
            "entries": [],
            "chain_anchor_hash": "",
        },
    )
    bad_anchor = _bundle()
    bad_anchor["window_anchor_hash"] = "ef" * 32
    with pytest.raises(ValueError, match="anchor or head"):
        verify_flight_record_bundle(bad_anchor)
    bad_head = _bundle()
    bad_head["head_hash"] = "11" * 32
    with pytest.raises(ValueError, match="anchor or head"):
        verify_flight_record_bundle(bad_head)


def test_memory_trim_drops_an_account_whose_rows_have_all_expired() -> None:
    """A trim that finds only expired rows removes the account."""
    store = MemoryFlightBundleStore()
    store.append("aged", "{}", 1.0)
    store._rows["aged"] = [(1.0, "{}")]
    store._trim("aged", 1.0 + SAFETY_FLIGHT_BUNDLE_TTL_S)
    assert "aged" not in store._rows


def test_sqlite_rolls_back_a_failed_append_and_a_failed_forget(tmp_path: Path) -> None:
    """A statement error leaves the shared SQLite file unchanged."""
    store = SqliteFlightBundleStore(tmp_path / "flight.sqlite")
    try:
        assert store.append("kept", "{}", 5.0) == 1
        store._conn.execute(
            "CREATE TRIGGER fail_insert BEFORE INSERT ON safety_flight_bundles "
            "BEGIN SELECT RAISE(ABORT, 'forced'); END",
        )
        with pytest.raises(sqlite3.IntegrityError):
            store.append("other", "{}", 6.0)
        store._conn.execute("DROP TRIGGER fail_insert")
        store._conn.execute(
            "CREATE TRIGGER fail_delete BEFORE DELETE ON safety_flight_bundles "
            "BEGIN SELECT RAISE(ABORT, 'forced'); END",
        )
        with pytest.raises(sqlite3.IntegrityError):
            store.forget("kept")
        store._conn.execute("DROP TRIGGER fail_delete")
        assert store.count("kept", 6.0) == 1
    finally:
        store.close()


def _start_redis(tmp_path: Path) -> tuple[subprocess.Popen[bytes], str]:
    """Start one private Redis for this test. The system service stays stopped."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            "redis-server",
            "--bind",
            "127.0.0.1",
            "--port",
            str(port),
            "--save",
            "",
            "--appendonly",
            "no",
            "--daemonize",
            "no",
            "--dir",
            str(tmp_path),
            "--dbfilename",
            "discard.rdb",
            "--logfile",
            "",
            "--loglevel",
            "warning",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"redis://127.0.0.1:{port}/0"
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            client = RedisFlightBundleStore(url)
            try:
                if client.count("ping", 0.0) == 0:
                    return process, url
            finally:
                client.close()
        except Exception:
            time.sleep(0.05)
    process.terminate()
    raise RuntimeError("private redis did not accept a count")


def test_two_redis_clients_share_one_flight_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two Redis connections see one append and one erasure."""
    process, url = _start_redis(tmp_path)
    try:
        first = RedisFlightBundleStore(url)
        second = RedisFlightBundleStore(url)
        try:
            assert first.append("redis-safety", "{}", 5.0) == 1
            assert second.count("redis-safety", 5.0) == 1
            assert second.forget("redis-safety") == 1
            assert first.count("redis-safety", 5.0) == 0
            first.close()
        finally:
            second.close()
        monkeypatch.setattr(
            "fluctara.config.shared_counters_db_path", lambda: str(tmp_path / "opened.sqlite")
        )
        monkeypatch.setattr("fluctara.config.redis_url", lambda: "")
        sqlite_opened = open_flight_bundle_store()
        try:
            assert isinstance(sqlite_opened, SqliteFlightBundleStore)
            assert sqlite_opened.append("sqlite-opened", "{}", 3.0) == 1
        finally:
            release_flight_bundle_store(sqlite_opened)
        monkeypatch.setattr("fluctara.config.shared_counters_db_path", lambda: "")
        monkeypatch.setattr("fluctara.config.redis_url", lambda: url)
        opened = open_flight_bundle_store()
        try:
            assert isinstance(opened, RedisFlightBundleStore)
            assert opened.append("opened", "{}", 8.0) == 1
        finally:
            release_flight_bundle_store(opened)
    finally:
        process.terminate()
        process.wait(timeout=120)
