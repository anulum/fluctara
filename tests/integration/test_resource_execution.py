# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resource execution integration
"""Exercise dispatch, retained bytes and restart recovery through the production coordinator."""

import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes
from fluctara.billing.resource_execution import ResourcePending, execute_resource
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_results import ResourceResults


@pytest.mark.parametrize("published", [False, True])
def test_abrupt_worker_exit_preserves_custody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, published: bool
) -> None:
    """Recover actual child-process commits after exit without connection cleanup."""
    from fluctara.billing.resource_execution import retrieve_resource

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os
import sys
from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_results import ResourceResults
ledger = ResourceLedger(sys.argv[1])
results = ResourceResults(sys.argv[1])
intent = ResourceIntent('owner', 'crash', 'binaural.v1', 'a'*64,
                        'technical.v1', 'FREE', 100, 200, 1)
row = ledger.reserve(intent, now=110)
worker = ledger.start('owner', row.operation_id)
assert worker is not None
if sys.argv[2] == 'True':
    left, right = AudioSynthesizer(44100).binaural(BinauralParams(), 0.1)
    data = stereo_to_wav_bytes(left, right, 44100, 16)
    results.publish('owner', row.operation_id, worker, data, 'audio/wav')
os._exit(73)
""",
            path,
            str(published),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert child.returncode == 73, child.stderr
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "crash", "binaural.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )

    def forbidden_dispatch() -> tuple[bytes, str]:
        """Reject replacement computation for a process whose outcome needs recovery."""
        pytest.fail("A dead worker does not authorize duplicate generation")

    try:
        row = ledger.reserve(intent, now=210)
        assert row.status == "started"
        if published:
            receipt, original = results.read("owner", row.operation_id)
            recovered = retrieve_resource(ledger, results, "owner", row.operation_id)
            assert recovered.data == original and original.startswith(b"RIFF")
            assert recovered.operation.artifact_sha256 == receipt.sha256
            assert recovered.operation.status == "succeeded"
            assert (
                execute_resource(ledger, results, intent, now=210, render=forbidden_dispatch)
                == recovered
            )
        else:
            with pytest.raises(ResourcePending):
                execute_resource(ledger, results, intent, now=210, render=forbidden_dispatch)
            assert ledger.get("owner", row.operation_id).status == "started"
        assert ledger.used("owner", "binaural.v1", 100, 200) == 1
        with pytest.raises(KeyError):
            retrieve_resource(ledger, results, "another-owner", row.operation_id)
    finally:
        results.close()
        ledger.close()


def test_retry_after_restart_returns_original_audio_without_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the real generator once and replay its persisted WAV after both connections restart."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    intent = ResourceIntent(
        "owner", "intent", "binaural.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )
    calls = 0

    def render() -> tuple[bytes, str]:
        """Use the actual production generator and record externally observed dispatch count."""
        nonlocal calls
        calls += 1
        engine = AudioSynthesizer(44100)
        left, right = engine.binaural(BinauralParams(), 0.1)
        return stereo_to_wav_bytes(left, right, 44100, 16), "audio/wav"

    ledger, results = ResourceLedger(path), ResourceResults(path)
    try:
        first = execute_resource(ledger, results, intent, now=110, render=render)
        assert first.operation.status == "succeeded" and first.data.startswith(b"RIFF")
    finally:
        results.close()
        ledger.close()
    ledger, results = ResourceLedger(path), ResourceResults(path)
    try:
        assert execute_resource(ledger, results, intent, now=210, render=render) == first
        assert calls == 1
    finally:
        results.close()
        ledger.close()


def test_unresolved_worker_does_not_redispatch_and_published_output_reconciles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay an unresolved worker, then recover its real retained bytes without a new callback."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "intent", "export.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )

    def forbidden_dispatch() -> tuple[bytes, str]:
        """Fail if recovery tries to replace already admitted work."""
        pytest.fail("Recovery must not redispatch")

    try:
        row = ledger.reserve(intent, now=110)
        worker = ledger.start("owner", row.operation_id)
        assert worker is not None
        with pytest.raises(ResourcePending):
            execute_resource(ledger, results, intent, now=110, render=forbidden_dispatch)
        results.publish("owner", row.operation_id, worker, b'{"rows":[]}', "application/json")
        recovered = execute_resource(ledger, results, intent, now=110, render=forbidden_dispatch)
        assert recovered.data == b'{"rows":[]}' and recovered.operation.status == "succeeded"
        assert ledger.used("owner", "export.v1", 100, 200) == 1
    finally:
        results.close()
        ledger.close()


@pytest.mark.parametrize("failure", ["generator", "storage"])
def test_confirmed_failure_releases_capacity_without_retrying_old_intent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """Actual invalid generation or SQL refusal releases one unit and keeps its intent terminal."""
    import sqlite3

    from fluctara.billing.resource_ledger import ResourceConflict

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "failed", "binaural.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )
    calls = 0

    def render() -> tuple[bytes, str]:
        """Use a real generator with an invalid duration only for the generation-failure case."""
        nonlocal calls
        calls += 1
        left, right = AudioSynthesizer(44100).binaural(
            BinauralParams(), -1 if failure == "generator" else 0.1
        )
        return stereo_to_wav_bytes(left, right, 44100, 16), "audio/wav"

    try:
        if failure == "storage":
            with closing(sqlite3.connect(path)) as db, db:
                db.execute(
                    "CREATE TRIGGER refuse_result BEFORE INSERT ON resource_results "
                    "BEGIN SELECT RAISE(ABORT,'storage refusal'); END"
                )
        with pytest.raises(ValueError if failure == "generator" else sqlite3.IntegrityError):
            execute_resource(ledger, results, intent, now=110, render=render)
        row = ledger.reserve(intent, now=110)
        assert row.status == "released"
        assert ledger.used("owner", "binaural.v1", 100, 200) == 0
        with pytest.raises(KeyError):
            results.receipt("owner", row.operation_id)
        with pytest.raises(ResourceConflict):
            execute_resource(ledger, results, intent, now=110, render=render)
        assert calls == 1
    finally:
        results.close()
        ledger.close()


@pytest.mark.parametrize("state", ["released", "started"])
def test_dispatch_transition_observes_concurrent_database_winner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """A real SQL trigger changes state before claim; the coordinator never invokes its renderer."""
    import sqlite3

    from fluctara.billing.resource_ledger import ResourceConflict

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "raced", "binaural.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )

    def forbidden_dispatch() -> tuple[bytes, str]:
        """Refuse a second dispatch after database custody has already changed."""
        pytest.fail("Database winner must prevent duplicate dispatch")

    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TRIGGER competing_transition BEFORE UPDATE ON resource_operations "
                "WHEN OLD.status='reserved' AND NEW.status='started' BEGIN "
                f"UPDATE resource_operations SET status='{state}',worker='{'b' * 32}' "
                "WHERE operation_id=OLD.operation_id; SELECT RAISE(IGNORE); END"
            )
        with pytest.raises(ResourceConflict if state == "released" else ResourcePending):
            execute_resource(ledger, results, intent, now=110, render=forbidden_dispatch)
        assert ledger.reserve(intent, now=110).status == state
        assert ledger.used("owner", "binaural.v1", 100, 200) == (0 if state == "released" else 1)
    finally:
        results.close()
        ledger.close()


def test_unavailable_encryption_prevents_admission_and_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing result encryption refuses the operation before reserving technical capacity."""
    from fluctara.db.field_seal import PHISealKeyUnset

    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "blocked", "binaural.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )

    def forbidden_dispatch() -> tuple[bytes, str]:
        """Refuse to generate bytes when durable custody cannot protect them."""
        pytest.fail("Missing encryption must prevent dispatch")

    try:
        with pytest.raises(PHISealKeyUnset):
            execute_resource(ledger, results, intent, now=110, render=forbidden_dispatch)
        assert ledger.used("owner", "binaural.v1", 100, 200) == 0
    finally:
        results.close()
        ledger.close()


@pytest.mark.parametrize("fault", ["missing", "digest"])
def test_completed_custody_failure_does_not_refund_or_rerender(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Missing output or an inconsistent settlement is surfaced without replacing completed work."""
    import sqlite3

    from fluctara.db.field_seal import PHISealCorruption

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "completed", "export.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )
    calls = 0

    def export() -> tuple[bytes, str]:
        """Produce an actual empty JSON export and count coordinator invocations."""
        nonlocal calls
        calls += 1
        return b'{"rows":[]}', "application/json"

    try:
        first = execute_resource(ledger, results, intent, now=110, render=export)
        with closing(sqlite3.connect(path)) as db, db:
            if fault == "missing":
                db.execute("DELETE FROM resource_result_chunks")
                db.execute("DELETE FROM resource_results")
            else:
                db.execute("UPDATE resource_operations SET artifact_sha256=?", ("f" * 64,))
        with pytest.raises(PHISealCorruption):
            execute_resource(ledger, results, intent, now=110, render=export)
        assert ledger.get("owner", first.operation.operation_id).status == "succeeded"
        assert ledger.used("owner", "export.v1", 100, 200) == 1
        assert calls == 1
    finally:
        results.close()
        ledger.close()


def test_archive_retry_preserves_existing_generator_attachment_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay the actual multichannel endpoint result with its original attachment filename."""
    import asyncio
    import io
    import zipfile

    from fluctara.api.v1.audio import MixRequest, generate_multichannel
    from fluctara.api.v1.audio_render_queue import RenderedStreamResponse

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    intent = ResourceIntent(
        "owner", "archive", "multichannel.v1", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )
    calls = 0

    def render() -> tuple[bytes, str, dict[str, str]]:
        """Invoke the registered generator handler and retain its declared response contract."""
        nonlocal calls
        calls += 1
        response = asyncio.run(
            generate_multichannel(
                MixRequest.model_validate(
                    {
                        "carriers": [
                            {
                                "type": "binaural",
                                "carrier_hz": 200.0,
                                "beat_hz": 8.0,
                                "amplitude": 0.5,
                            }
                        ],
                        "duration_s": 0.1,
                        "master_amplitude": 0.85,
                        "ramp_seconds": 2.0,
                        "sample_rate": 44100,
                    }
                )
            )
        )
        assert isinstance(response, RenderedStreamResponse)
        assert response.media_type == "application/zip"
        return (
            b"".join(response.chunks),
            response.media_type,
            {"Content-Disposition": response.headers["content-disposition"]},
        )

    try:
        first = execute_resource(ledger, results, intent, now=110, render=render)
        assert first.headers == {"content-disposition": "attachment; filename=multichannel.zip"}
        with zipfile.ZipFile(io.BytesIO(first.data)) as archive:
            assert archive.namelist()
            assert all(archive.read(name).startswith(b"RIFF") for name in archive.namelist())
        assert execute_resource(ledger, results, intent, now=110, render=render) == first
        assert calls == 1
    finally:
        results.close()
        ledger.close()


@pytest.mark.parametrize("order", ["release-first", "publish-first", "race"])
@pytest.mark.parametrize("require_admission", [True, False])
def test_release_and_publication_cannot_split_result_from_capacity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, order: str, require_admission: bool
) -> None:
    """Independent connections serialise revocation against real native output publication."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from fluctara.billing.resource_execution import retrieve_resource
    from fluctara.billing.resource_ledger import ResourceConflict
    from fluctara.billing.resource_results import ResourceResultConflict

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "fencing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    left, right = AudioSynthesizer(8000).binaural(BinauralParams(), 0.1)
    wav = stereo_to_wav_bytes(left, right, 8000, 16)
    intent = ResourceIntent(
        "owner", order, "audio_generations", "a" * 64, "technical.v1", "FREE", 100, 200, 1
    )
    barrier = Barrier(2)
    try:
        row = ledger.reserve(intent, now=110)
        worker = ledger.start("owner", row.operation_id)
        assert worker is not None

        def publish() -> bool:
            """Attempt actual encrypted publication, refusing a revoked dispatch token."""
            if order == "race":
                barrier.wait(timeout=300)
            try:
                results.publish(
                    "owner",
                    row.operation_id,
                    worker,
                    wav,
                    "audio/wav",
                    require_admission=require_admission,
                )
            except ResourceResultConflict:
                return False
            return True

        def release() -> bool:
            """Attempt worker-confirmed release, refusing any already-published result."""
            if order == "race":
                barrier.wait(timeout=300)
            try:
                ledger.release("owner", row.operation_id, worker=worker)
            except ResourceConflict:
                return False
            return True

        if order == "race":
            with ThreadPoolExecutor(max_workers=2) as pool:
                publication, cancellation = pool.submit(publish), pool.submit(release)
                published, released = (
                    publication.result(timeout=300),
                    cancellation.result(timeout=300),
                )
        elif order == "release-first":
            released, published = release(), publish()
        else:
            published, released = publish(), release()
        assert published != released
        assert ledger.used("owner", "audio_generations", 100, 200) == int(published)
        if published:
            assert retrieve_resource(ledger, results, "owner", row.operation_id).data == wav
            assert ledger.get("owner", row.operation_id).status == "succeeded"
        else:
            assert ledger.get("owner", row.operation_id).status == "released"
            with pytest.raises(KeyError):
                results.receipt("owner", row.operation_id)
    finally:
        results.close()
        ledger.close()


def test_failure_observer_error_never_blocks_confirmed_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing reason recorder is logged while the confirmed failure still releases capacity."""
    from fluctara.billing.resource_execution import render_started

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    seen: list[str] = []

    def observer(exc: Exception) -> None:
        """Observe the failure while the reservation is still running, then fail itself."""
        seen.append(ledger.get("owner", operation.operation_id).status)
        raise RuntimeError("reason storage unavailable")

    def render() -> tuple[bytes, str]:
        """Fail before producing any retained asset."""
        raise ValueError("generator refused")

    try:
        operation = ledger.reserve(
            ResourceIntent("owner", "observed", "audio", "a" * 64, "t.v1", "FREE", 100, 200, 5),
            now=110,
        )
        worker = ledger.start("owner", operation.operation_id)
        assert worker is not None
        with pytest.raises(ValueError, match="generator refused"):
            render_started(ledger, results, operation, worker, render, before_release=observer)
        assert seen == ["started"]
        assert ledger.get("owner", operation.operation_id).status == "released"
    finally:
        results.close()
        ledger.close()


def test_stream_settlement_mismatch_closes_the_verified_spool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A retained result that contradicts ledger settlement is refused and its spool is freed."""
    import os
    import sqlite3

    from fluctara.billing.resource_execution import retrieve_resource_stream
    from fluctara.db.field_seal import PHISealCorruption

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-execution-key")
    path = str(tmp_path / "billing.db")
    ledger, results = ResourceLedger(path), ResourceResults(path)
    try:
        engine = AudioSynthesizer(44100)
        left, right = engine.binaural(BinauralParams(), 0.1)
        wav = stereo_to_wav_bytes(left, right, 44100, 16)
        intent = ResourceIntent("owner", "settled", "audio", "b" * 64, "t.v1", "FREE", 100, 200, 5)
        output = execute_resource(
            ledger, results, intent, now=110, render=lambda: (wav, "audio/wav")
        )
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE resource_operations SET artifact_sha256=?", ("c" * 64,))
        descriptors = len(os.listdir("/proc/self/fd"))
        with pytest.raises(PHISealCorruption, match="does not match"):
            retrieve_resource_stream(ledger, results, "owner", output.operation.operation_id)
        assert len(os.listdir("/proc/self/fd")) == descriptors
    finally:
        results.close()
        ledger.close()
