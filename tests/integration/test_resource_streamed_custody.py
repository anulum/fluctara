# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Streamed result custody integration
"""Publish results chunk by chunk into sealed custody and settle them without reading back.

Every test uses the real billing database, the real PHI seal and the production
ledger. Spool faults replace ``tempfile.TemporaryFile`` the same way the verified
delivery tests do, because the operating system cannot be made to fail on demand.
"""

from __future__ import annotations

import io
import sqlite3
import tempfile
import tracemalloc
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from typing_extensions import Buffer

from fluctara.billing.resource_execution import render_started, retrieve_resource_stream
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger, ResourceOperation
from fluctara.billing.resource_results import (
    ResourceResults,
    ResourceResultUnavailable,
    ResourceStorageFull,
)

KEY = "synthetic-streamed-custody-key"
CONTENT = bytes(range(256)) * 3000  # 768 000 bytes: three full stored chunks and a partial one.


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Configure result encryption and return an isolated billing database path."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", KEY)
    return str(tmp_path / "billing.db")


def _pieces(data: bytes, size: int) -> Iterator[bytes]:
    """Yield ``data`` in pieces of ``size`` bytes."""
    for offset in range(0, len(data), size):
        yield data[offset : offset + size]


def _started(ledger: ResourceLedger, intent_key: str = "stream") -> tuple[ResourceOperation, str]:
    """Reserve and start one operation, returning it with its worker token."""
    intent = ResourceIntent(
        "owner", intent_key, "audio_generations", "a" * 64, "technical.v1", "FREE", 100, 200, 5
    )
    operation = ledger.reserve(intent, now=110)
    worker = ledger.start("owner", operation.operation_id)
    assert worker is not None
    return operation, worker


def _stored_rows(path: str) -> tuple[int, int]:
    """Count retained receipts and chunks."""
    with closing(sqlite3.connect(path)) as db, db:
        receipts = db.execute("SELECT COUNT(*) FROM resource_results").fetchone()[0]
        chunks = db.execute("SELECT COUNT(*) FROM resource_result_chunks").fetchone()[0]
    return int(receipts), int(chunks)


def test_streamed_publication_matches_single_buffer_publication(database: str) -> None:
    """Odd-sized pieces produce the same digest, size, chunking and bytes as one buffer."""
    results = ResourceResults(database)
    try:
        whole = results.publish(
            "owner", "a" * 32, "b" * 32, CONTENT, "audio/wav", require_admission=False
        )
        streamed = results.publish_stream(
            "owner",
            "c" * 32,
            "d" * 32,
            _pieces(CONTENT, 70_001),
            "audio/wav",
            require_admission=False,
        )
        assert (streamed.sha256, streamed.size, streamed.chunks) == (
            whole.sha256,
            whole.size,
            whole.chunks,
        )
        assert whole.chunks == 3
        assert results.read("owner", "c" * 32) == (streamed, CONTENT)
    finally:
        results.close()


def test_identical_streamed_replay_returns_the_existing_receipt(database: str) -> None:
    """Publishing the same result again, in other pieces, stores nothing new."""
    results = ResourceResults(database)
    try:
        first = results.publish_stream(
            "owner",
            "a" * 32,
            "b" * 32,
            _pieces(CONTENT, 1000),
            "audio/wav",
            require_admission=False,
        )
        again = results.publish_stream(
            "owner",
            "a" * 32,
            "b" * 32,
            _pieces(CONTENT, 262_144),
            "audio/wav",
            require_admission=False,
        )
        assert again == first
        assert _stored_rows(database) == (1, 3)
    finally:
        results.close()


def test_failure_while_producing_chunks_publishes_nothing(database: str) -> None:
    """A renderer that fails part-way leaves no receipt and no chunk behind."""

    def failing() -> Iterator[bytes]:
        """Yield half a megabyte, then fail like a renderer running out of input."""
        yield CONTENT[:500_000]
        raise ValueError("renderer input exhausted")

    results = ResourceResults(database)
    try:
        with pytest.raises(ValueError, match="renderer input exhausted"):
            results.publish_stream(
                "owner", "a" * 32, "b" * 32, failing(), "audio/wav", require_admission=False
            )
        with pytest.raises(KeyError):
            results.receipt("owner", "a" * 32)
        assert _stored_rows(database) == (0, 0)
    finally:
        results.close()


def test_storage_budget_stops_sealing_before_the_render_is_consumed(database: str) -> None:
    """Once the sealed spool alone exceeds the budget, no further chunk is requested."""
    requested = 0

    def endless() -> Iterator[bytes]:
        """Yield 256 KiB blocks for as long as the consumer keeps asking."""
        nonlocal requested
        while True:
            requested += 1
            yield CONTENT[:262_144]

    results = ResourceResults(database, max_stored_bytes=2_000_000)
    try:
        with pytest.raises(ResourceStorageFull):
            results.publish_stream(
                "owner", "a" * 32, "b" * 32, endless(), "audio/wav", require_admission=False
            )
        assert requested < 10
        assert _stored_rows(database) == (0, 0)
    finally:
        results.close()


def test_unavailable_sealing_spool_refuses_publication(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a writable spool directory nothing is sealed or stored."""

    def unavailable(*_args: object, **_kwargs: object) -> io.BytesIO:
        """Fail like a full or read-only temporary directory."""
        raise OSError("no space left on device")

    results = ResourceResults(database)
    monkeypatch.setattr(tempfile, "TemporaryFile", unavailable)
    try:
        with pytest.raises(ResourceResultUnavailable):
            results.publish(
                "owner", "a" * 32, "b" * 32, CONTENT, "audio/wav", require_admission=False
            )
        assert _stored_rows(database) == (0, 0)
    finally:
        results.close()


@pytest.mark.parametrize("short_write", [1, 2])
def test_short_spool_write_refuses_publication(
    database: str, monkeypatch: pytest.MonkeyPatch, short_write: int
) -> None:
    """A partial write of a length prefix or an envelope stops publication."""

    class ShortWriteSpool(io.BytesIO):
        """Shorten one selected write by a byte."""

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            """Start counting writes."""
            super().__init__()
            self.calls = 0

        def write(self, data: Buffer, /) -> int:
            """Count writes and shorten the selected one."""
            self.calls += 1
            if self.calls == short_write:
                return max(0, memoryview(data).nbytes - 1)
            return super().write(data)

    results = ResourceResults(database)
    monkeypatch.setattr(tempfile, "TemporaryFile", ShortWriteSpool)
    try:
        with pytest.raises(ResourceResultUnavailable):
            results.publish(
                "owner", "a" * 32, "b" * 32, CONTENT, "audio/wav", require_admission=False
            )
        assert _stored_rows(database) == (0, 0)
    finally:
        results.close()


def test_truncated_spool_read_rolls_back_publication(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A spool that returns fewer bytes than it recorded aborts the write transaction."""

    class TruncatingSpool(io.BytesIO):
        """Return one byte less than requested once reading starts."""

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            """Accept the temporary-file arguments of the replaced factory."""
            super().__init__()

        def read(self, size: int | None = -1, /) -> bytes:
            """Read normally for length prefixes and short for envelopes."""
            data = super().read(size)
            return data[:-1] if size is not None and size > 8 else data

    results = ResourceResults(database)
    monkeypatch.setattr(tempfile, "TemporaryFile", TruncatingSpool)
    try:
        with pytest.raises(ResourceResultUnavailable):
            results.publish(
                "owner", "a" * 32, "b" * 32, CONTENT, "audio/wav", require_admission=False
            )
        assert _stored_rows(database) == (0, 0)
    finally:
        results.close()


def test_render_started_settles_a_chunked_result_without_reading_it_back(database: str) -> None:
    """A 64 MiB chunked render settles with far less than its size in allocations.

    Settlement uses the publication receipt; delivery still verifies and streams the
    exact bytes afterwards.
    """
    ledger, results = ResourceLedger(database), ResourceResults(database, max_stored_bytes=2**30)
    block = bytes(range(256)) * 256  # 65 536 bytes

    def render() -> tuple[Iterator[bytes], str]:
        """Produce 1 024 blocks of 64 KiB lazily."""
        return (block for _ in range(1024)), "application/octet-stream"

    try:
        operation, worker = _started(ledger)
        tracemalloc.start()
        try:
            settled = render_started(ledger, results, operation, worker, render)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert settled.status == "succeeded"
        assert peak < 16 * 1024 * 1024
        stream = retrieve_resource_stream(ledger, results, "owner", operation.operation_id)
        try:
            assert stream.size == 64 * 1024 * 1024
            assert all(chunk == block * 4 for chunk in stream.chunks)
        finally:
            stream.close()
    finally:
        results.close()
        ledger.close()


def test_render_started_releases_a_render_that_fails_part_way(database: str) -> None:
    """A chunk failure is a confirmed failure: the observer sees it and capacity returns."""
    ledger, results = ResourceLedger(database), ResourceResults(database)
    observed: list[Exception] = []

    def render() -> tuple[Iterator[bytes], str, dict[str, str]]:
        """Fail after producing one chunk."""

        def chunks() -> Iterator[bytes]:
            """Yield once, then fail."""
            yield CONTENT
            raise RuntimeError("synthesis stopped")

        return chunks(), "audio/wav", {"content-disposition": "attachment; filename=x.wav"}

    try:
        operation, worker = _started(ledger)
        with pytest.raises(RuntimeError, match="synthesis stopped"):
            render_started(
                ledger, results, operation, worker, render, before_release=observed.append
            )
        assert [str(exc) for exc in observed] == ["synthesis stopped"]
        assert ledger.get("owner", operation.operation_id).status == "released"
        assert _stored_rows(database) == (0, 0)
    finally:
        results.close()
        ledger.close()
