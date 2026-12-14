# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Retained resource result integration
"""Exercise encrypted result publication with actual generator output and SQL failures."""

import hashlib
import io
import json
import sqlite3
import tempfile
import wave
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest
from typing_extensions import Buffer

from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_results import (
    ResourceResultConflict,
    ResourceResults,
    ResourceResultUnavailable,
)
from fluctara.db.field_seal import PHISealCorruption, PHISealKeyUnset, seal


@pytest.mark.parametrize(
    "fault", ["receipt", "json", "missing", "array", "position", "base64", "extra", "blob"]
)
def test_malformed_encrypted_custody_is_not_pending_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Malformed durable content stays a corruption error through unsettled-result recovery."""
    from fluctara.billing.resource_execution import retrieve_resource

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "damaged", "audio_generations", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )
    try:
        row = ledger.reserve(intent, now=110)
        worker = ledger.start("owner", row.operation_id)
        assert worker is not None
        results.publish("owner", row.operation_id, worker, b"original", "application/octet-stream")
        with closing(sqlite3.connect(path)) as db, db:
            identity = db.execute("SELECT identity FROM resource_results").fetchone()[0]
            payload: dict[str, object] = {
                "identity": identity,
                "position": 0,
                "data": "b3JpZ2luYWw=",
            }
            if fault == "receipt":
                db.execute("UPDATE resource_results SET receipt=?", (seal("{}"),))
            else:
                if fault == "missing":
                    del payload["data"]
                elif fault == "position":
                    payload["position"] = False
                elif fault == "base64":
                    payload["data"] = "invalid!"
                elif fault == "extra":
                    payload["unexpected"] = "field"
                content = (
                    "{" if fault == "json" else "[]" if fault == "array" else json.dumps(payload)
                )
                encrypted: str | bytes = b"not-text" if fault == "blob" else seal(content)
                db.execute("UPDATE resource_result_chunks SET payload=?", (encrypted,))
        with pytest.raises(PHISealCorruption):
            retrieve_resource(ledger, results, "owner", row.operation_id)
        assert ledger.get("owner", row.operation_id).status == "started"
        assert ledger.used("owner", "audio_generations", 100, 200) == 1
    finally:
        results.close()
        ledger.close()


def test_failed_schema_initialization_rolls_back_and_reopens(tmp_path: Path) -> None:
    """A conflicting SQLite object cannot leave half-created custody or a held write lock."""
    path = str(tmp_path / "billing.db")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE existing_customer_data (value TEXT)")
        db.execute("INSERT INTO existing_customer_data VALUES ('preserve')")
        db.execute("CREATE INDEX resource_result_chunks ON existing_customer_data(value)")
    with pytest.raises(sqlite3.OperationalError):
        ResourceResults(path)
    with closing(sqlite3.connect(path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert db.execute("SELECT * FROM existing_customer_data").fetchall() == [("preserve",)]
        assert (
            db.execute("SELECT name FROM sqlite_master WHERE name='resource_results'").fetchall()
            == []
        )
        db.execute("DROP INDEX resource_result_chunks")
    results = ResourceResults(path)
    results.close()


def test_render_result_reopens_and_settles_after_response_loss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Actual multi-chunk WAV output survives restart before ledger settlement, byte for byte."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    engine = AudioSynthesizer(44100)
    left, right = engine.binaural(BinauralParams(), 2)
    wav = stereo_to_wav_bytes(left, right, 44100, 16)
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    try:
        request = ResourceIntent(
            "owner", "render", "binaural.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
        )
        operation = ledger.reserve(request, now=110)
        worker = ledger.start("owner", operation.operation_id)
        assert worker is not None
        receipt = results.publish("owner", operation.operation_id, worker, wav, "audio/wav")
        assert receipt.chunks == 2
        assert receipt.sha256 == hashlib.sha256(wav).hexdigest()
        assert ledger.get("owner", operation.operation_id).status == "started"
    finally:
        results.close()
        ledger.close()
    ledger, results = ResourceLedger(path), ResourceResults(path)
    try:
        retained, body = results.read("owner", operation.operation_id)
        assert retained == receipt and body == wav
        with wave.open(io.BytesIO(body)) as parsed:
            assert (parsed.getnchannels(), parsed.getframerate(), parsed.getnframes()) == (
                2,
                44100,
                88200,
            )
        assert ledger.start("owner", operation.operation_id) is None
        done = ledger.finish(
            "owner",
            operation.operation_id,
            retained.worker,
            artifact=operation.operation_id,
            sha256=retained.sha256,
        )
        assert done.status == "succeeded"
        assert (
            results.publish("owner", operation.operation_id, worker, wav, "audio/wav") == retained
        )
        assert ledger.used("owner", "binaural.v1", 100, 200) == 1
        with pytest.raises(KeyError):
            results.read("foreign", operation.operation_id)
        with pytest.raises(ResourceResultConflict):
            results.publish(
                "owner", operation.operation_id, worker, b"different result", "audio/wav"
            )
        assert results.read("owner", operation.operation_id)[1] == wav
        with closing(sqlite3.connect(path)) as db, db:
            assert (
                db.execute("SELECT receipt FROM resource_results").fetchone()[0].startswith("phi1:")
            )
            assert all(
                row[0].startswith("phi1:")
                for row in db.execute("SELECT payload FROM resource_result_chunks")
            )
    finally:
        results.close()
        ledger.close()


def test_publication_rolls_back_all_chunks_after_database_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real trigger rejects the second chunk; neither receipt nor first chunk survives."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    path = str(tmp_path / "results.db")
    results = ResourceResults(path)
    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TRIGGER refuse_second BEFORE INSERT ON resource_result_chunks "
                "WHEN NEW.position=1 BEGIN SELECT RAISE(ABORT,'storage refusal'); END"
            )
        with pytest.raises(sqlite3.IntegrityError):
            results.publish(
                "owner",
                "a" * 32,
                "b" * 32,
                b"x" * 300000,
                "application/octet-stream",
                require_admission=False,
            )
        with pytest.raises(KeyError):
            results.receipt("owner", "a" * 32)
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute("SELECT COUNT(*) FROM resource_result_chunks").fetchone()[0] == 0
            db.execute("DROP TRIGGER refuse_second")
        results.publish(
            "owner",
            "a" * 32,
            "b" * 32,
            b"restored",
            "application/octet-stream",
            require_admission=False,
        )
        assert results.read("owner", "a" * 32)[1] == b"restored"
    finally:
        results.close()


def test_missing_chunk_refuses_partial_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A storage-level missing chunk is reported rather than delivering a truncated result."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    path = str(tmp_path / "results.db")
    results = ResourceResults(path)
    try:
        results.publish(
            "owner",
            "a" * 32,
            "b" * 32,
            b"x" * 300000,
            "application/octet-stream",
            require_admission=False,
        )
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM resource_result_chunks WHERE position=1")
        with pytest.raises(PHISealCorruption):
            results.read("owner", "a" * 32)
    finally:
        results.close()


def test_missing_key_never_publishes_plaintext(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even development writes require encryption; a missing key leaves no retained result."""
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    results = ResourceResults(str(tmp_path / "results.db"))
    try:
        with pytest.raises(PHISealKeyUnset):
            results.publish(
                "owner",
                "a" * 32,
                "b" * 32,
                b"private",
                "application/octet-stream",
                require_admission=False,
            )
        with pytest.raises(KeyError):
            results.receipt("owner", "a" * 32)
    finally:
        results.close()


@pytest.mark.parametrize("fault", ["plaintext", "other_receipt", "chunk_gap", "other_chunk"])
def test_inconsistent_stored_custody_refuses_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Wrong row association or unsealed storage cannot deliver bytes under another receipt."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    path = str(tmp_path / "results.db")
    results = ResourceResults(path)
    try:
        results.publish(
            "first",
            "a" * 32,
            "b" * 32,
            b"first output",
            "application/octet-stream",
            require_admission=False,
        )
        results.publish(
            "second",
            "c" * 32,
            "d" * 32,
            b"second output",
            "application/octet-stream",
            require_admission=False,
        )
        with closing(sqlite3.connect(path)) as db, db:
            rows = db.execute(
                "SELECT identity,receipt FROM resource_results ORDER BY rowid"
            ).fetchall()
            first, second = rows[0][0], rows[1][0]
            if fault in {"plaintext", "other_receipt"}:
                db.execute(
                    "UPDATE resource_results SET receipt=? WHERE identity=?",
                    ("{}" if fault == "plaintext" else rows[1][1], first),
                )
            elif fault == "chunk_gap":
                db.execute(
                    "UPDATE resource_result_chunks SET position=1 WHERE identity=?", (first,)
                )
            else:
                payload = db.execute(
                    "SELECT payload FROM resource_result_chunks WHERE identity=?", (second,)
                ).fetchone()[0]
                db.execute(
                    "UPDATE resource_result_chunks SET payload=? WHERE identity=?", (payload, first)
                )
        with pytest.raises(PHISealCorruption):
            results.read("first", "a" * 32)
        assert results.read("second", "c" * 32)[1] == b"second output"
    finally:
        results.close()


def test_empty_result_in_memory_retains_its_exact_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty exporter result has a valid digest and no fabricated content chunk."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    results = ResourceResults(":memory:")
    try:
        receipt = results.publish(
            "owner", "a" * 32, "b" * 32, b"", "application/octet-stream", require_admission=False
        )
        assert receipt.size == 0 and receipt.chunks == 0
        assert results.read("owner", "a" * 32) == (receipt, b"")
        stream = results.open_verified("owner", "a" * 32)
        assert stream.receipt == receipt and list(stream) == []
        with pytest.raises(StopIteration):
            next(stream)
    finally:
        results.close()


@pytest.mark.parametrize("minimum_bytes", [-1, True])
def test_capacity_lower_bound_requires_a_nonnegative_integer(
    monkeypatch: pytest.MonkeyPatch, minimum_bytes: object
) -> None:
    """Invalid caller estimates cannot weaken the retained-storage capacity check."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    results = ResourceResults(":memory:")
    try:
        with pytest.raises(ValueError):
            # The contract under test is the runtime refusal of values the annotation excludes.
            results.ensure_capacity(cast(int, minimum_bytes))
    finally:
        results.close()


@pytest.mark.parametrize("short_write", [1, 2])
def test_verified_stream_refuses_incomplete_encrypted_spool_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    short_write: int,
) -> None:
    """A partial local-filesystem write refuses delivery before an iterator exists."""

    class ShortWriteSpool(io.BytesIO):
        """Return one short write at the selected envelope-write boundary."""

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            super().__init__()
            self.calls = 0

        def write(self, data: Buffer, /) -> int:
            """Count envelope writes and shorten the selected one by a byte."""
            self.calls += 1
            if self.calls == short_write:
                return max(0, memoryview(data).nbytes - 1)
            return super().write(data)

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    results = ResourceResults(str(tmp_path / "results.db"))
    try:
        results.publish(
            "owner",
            "a" * 32,
            "b" * 32,
            b"result",
            "application/octet-stream",
            require_admission=False,
        )
        # Publication spools too; the fault targets only the delivery spool.
        monkeypatch.setattr(tempfile, "TemporaryFile", ShortWriteSpool)
        with pytest.raises(ResourceResultUnavailable):
            results.open_verified("owner", "a" * 32)
    finally:
        results.close()


def test_verified_stream_detects_truncated_spool_before_iteration_completes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Authenticated spool loss after validation cannot become a partial result."""

    class TruncatedSpool(io.BytesIO):
        """Lose the local envelope only when validation rewinds for delivery."""

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            super().__init__()

        def seek(self, offset: int, whence: int = 0, /) -> int:
            position = super().seek(offset, whence)
            if offset == 0 and whence == 0 and self.getbuffer().nbytes:
                super().truncate(0)
            return position

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    results = ResourceResults(str(tmp_path / "results.db"))
    try:
        results.publish(
            "owner",
            "a" * 32,
            "b" * 32,
            b"result",
            "application/octet-stream",
            require_admission=False,
        )
        # Publication spools too; the fault targets only the delivery spool.
        monkeypatch.setattr(tempfile, "TemporaryFile", TruncatedSpool)
        stream = results.open_verified("owner", "a" * 32)
        with pytest.raises(PHISealCorruption):
            next(stream)
        with pytest.raises(StopIteration):
            next(stream)
    finally:
        results.close()


@pytest.mark.parametrize("fault", ["short-header", "short-envelope", "invalid-utf8"])
def test_verified_stream_auths_local_spool_before_each_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Post-validation local spool damage cannot become unauthenticated output."""

    class DamagedSpool(io.BytesIO):
        """Damage the first envelope only when validation rewinds for delivery."""

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            super().__init__()
            self.damaged = False

        def seek(self, offset: int, whence: int = 0, /) -> int:
            position = super().seek(offset, whence)
            if offset != 0 or whence != 0 or self.damaged or not self.getbuffer().nbytes:
                return position
            original = self.getvalue()
            if fault == "short-header":
                replacement = b"\x00"
            elif fault == "short-envelope":
                replacement = len(original).to_bytes(8, "big") + original[8:]
            else:
                replacement = original[:8] + b"\xff" + original[9:]
            self.damaged = True
            super().seek(0)
            super().truncate(0)
            super().write(replacement)
            return super().seek(0)

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    results = ResourceResults(str(tmp_path / "results.db"))
    try:
        results.publish(
            "owner",
            "a" * 32,
            "b" * 32,
            b"result",
            "application/octet-stream",
            require_admission=False,
        )
        # Publication spools too; the fault targets only the delivery spool.
        monkeypatch.setattr(tempfile, "TemporaryFile", DamagedSpool)
        stream = results.open_verified("owner", "a" * 32)
        with pytest.raises(PHISealCorruption):
            next(stream)
        with pytest.raises(StopIteration):
            next(stream)
    finally:
        results.close()


def test_verified_result_streams_use_independent_bounded_spools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent public readers return exact chunks and release encrypted spools."""
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    path = str(tmp_path / "results.db")
    data = b"verified-retained-audio" * 40000
    results = ResourceResults(path)
    try:
        receipt = results.publish(
            "owner",
            "a" * 32,
            "b" * 32,
            data,
            "application/octet-stream",
            require_admission=False,
        )
        streams = [results.open_verified("owner", "a" * 32) for _ in range(4)]

        def consume(index: int) -> tuple[bytes, list[int]]:
            """Collect one public stream while retaining observable chunk boundaries."""
            chunks = list(streams[index])
            return b"".join(chunks), [len(chunk) for chunk in chunks]

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(consume, range(4)))
        assert all(body == data for body, _ in outcomes)
        assert all(
            len(lengths) == receipt.chunks and max(lengths) < len(data) for _, lengths in outcomes
        )

        abandoned = results.open_verified("owner", "a" * 32)
        with closing(sqlite3.connect(path, timeout=0)) as db, db:
            db.execute("BEGIN EXCLUSIVE")
            assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (1,)
        abandoned.close()
    finally:
        results.close()


def test_verified_stream_refuses_corruption_before_returning_an_iterator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malformed later chunk fails before a successful response can expose earlier bytes."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    path = str(tmp_path / "results.db")
    results = ResourceResults(path)
    try:
        results.publish(
            "owner",
            "a" * 32,
            "b" * 32,
            b"x" * 300000,
            "application/octet-stream",
            require_admission=False,
        )
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "UPDATE resource_result_chunks SET payload=? WHERE position=1", (seal("{}"),)
            )
        with pytest.raises(PHISealCorruption):
            results.open_verified("owner", "a" * 32)
        with closing(sqlite3.connect(path, timeout=0)) as db, db:
            db.execute("BEGIN EXCLUSIVE")
            assert db.execute("SELECT COUNT(*) FROM resource_result_chunks").fetchone() == (2,)
    finally:
        results.close()


@pytest.mark.parametrize(
    "headers",
    [
        {"Set-Cookie": "session=not-a-result-header"},
        {"Content-Disposition": "attachment\r\nwrong"},
        {"Content-Disposition": "attachment", "content-disposition": "different"},
    ],
)
def test_invalid_response_headers_leave_no_published_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]
) -> None:
    """Only the current generator attachment/provenance contract can enter result custody."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    results = ResourceResults(str(tmp_path / "results.db"))
    try:
        with pytest.raises(ValueError):
            results.publish(
                "owner",
                "a" * 32,
                "b" * 32,
                b"output",
                "application/zip",
                headers=headers,
                require_admission=False,
            )
        with pytest.raises(KeyError):
            results.receipt("owner", "a" * 32)
    finally:
        results.close()


@pytest.mark.parametrize("budget", [1, 2000])
def test_storage_budget_rolls_back_without_losing_retained_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: int
) -> None:
    """Receipt/chunk overflow is atomic and lowering capacity preserves exact old replays."""
    from fluctara.billing.resource_results import ResourceStorageFull

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    path = str(tmp_path / "results.db")
    engine = AudioSynthesizer(8000)
    left, right = engine.binaural(BinauralParams(), 0.1)
    wav = stereo_to_wav_bytes(left, right, 8000, 16)
    full = ResourceResults(path)
    receipt = full.publish("owner", "a" * 32, "b" * 32, wav, "audio/wav", require_admission=False)
    full.close()
    limited = ResourceResults(path, max_stored_bytes=budget)
    try:
        with pytest.raises(ResourceStorageFull):
            limited.ensure_capacity()
        assert limited.read("owner", "a" * 32) == (receipt, wav)
        assert (
            limited.publish("owner", "a" * 32, "b" * 32, wav, "audio/wav", require_admission=False)
            == receipt
        )
        with pytest.raises(ResourceStorageFull):
            limited.publish("owner", "c" * 32, "d" * 32, wav, "audio/wav", require_admission=False)
        with pytest.raises(KeyError):
            limited.receipt("owner", "c" * 32)
    finally:
        limited.close()
    empty = ResourceResults(str(tmp_path / "empty.db"), max_stored_bytes=budget)
    try:
        empty.ensure_capacity()
        with pytest.raises(ResourceStorageFull):
            empty.publish("owner", "c" * 32, "d" * 32, wav, "audio/wav", require_admission=False)
        with closing(sqlite3.connect(tmp_path / "empty.db")) as db, db:
            assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (0,)
            assert db.execute("SELECT COUNT(*) FROM resource_result_chunks").fetchone() == (0,)
    finally:
        empty.close()


@pytest.mark.parametrize("budget", [0, -1, True])
def test_invalid_storage_budget_refuses_before_opening_database(
    tmp_path: Path, budget: int
) -> None:
    """Invalid operator limits cannot silently disable custody protection."""
    path = tmp_path / "invalid.db"
    with pytest.raises(ValueError, match="positive integer"):
        ResourceResults(str(path), max_stored_bytes=budget)
    assert not path.exists()


def test_independent_publishers_cannot_exceed_shared_storage_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent native-result publications serialise actual encrypted capacity admission."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from fluctara.billing.resource_results import ResourceStorageFull

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-resource-result-key")
    engine = AudioSynthesizer(8000)
    left, right = engine.binaural(BinauralParams(), 0.1)
    wav = stereo_to_wav_bytes(left, right, 8000, 16)
    reference = str(tmp_path / "reference.db")
    store = ResourceResults(reference)
    store.publish("owner", "a" * 32, "b" * 32, wav, "audio/wav", require_admission=False)
    store.close()
    with closing(sqlite3.connect(reference)) as db, db:
        budget = db.execute(
            "SELECT (SELECT SUM(length(receipt)) FROM resource_results) + "
            "(SELECT SUM(length(payload)) FROM resource_result_chunks)"
        ).fetchone()[0]
    path = str(tmp_path / "race.db")
    stores = [ResourceResults(path, max_stored_bytes=budget) for _ in range(2)]
    barrier = Barrier(2)

    def publish(index: int) -> str | None:
        """Race two independently opened connections after both observe available room."""
        store = stores[index]
        store.ensure_capacity()
        barrier.wait(timeout=10)
        operation = ("c" if index == 0 else "d") * 32
        try:
            store.publish("owner", operation, "b" * 32, wav, "audio/wav", require_admission=False)
        except ResourceStorageFull:
            return None
        return operation

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(publish, [0, 1]))
        winners = [value for value in outcomes if value is not None]
        assert len(winners) == 1
        assert stores[0].read("owner", winners[0])[1] == wav
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (1,)
            assert db.execute(
                "SELECT (SELECT SUM(length(receipt)) FROM resource_results) + "
                "(SELECT SUM(length(payload)) FROM resource_result_chunks)"
            ).fetchone() == (budget,)
    finally:
        for store in stores:
            store.close()
