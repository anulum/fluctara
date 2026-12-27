# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite backup CLI integration tests

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.cli import main


def _make_user_db(path: Path) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT NOT NULL)")
        conn.execute("INSERT INTO users (id, email) VALUES ('u1', 'user@example.test')")
        conn.commit()


def _email_from(path: Path) -> str:
    with closing(sqlite3.connect(path)) as conn, conn:
        row = conn.execute("SELECT email FROM users WHERE id = 'u1'").fetchone()
    assert row is not None
    return str(row[0])


def test_sqlite_backup_verify_and_restore_cli_roundtrip(tmp_path: Path) -> None:
    """The operator CLI creates, verifies, and restores a real SQLite backup."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backups"
    restored = tmp_path / "restore" / "auth.db"
    _make_user_db(source)

    assert (
        main(
            [
                "ops",
                "sqlite-backup",
                "--reason",
                "predeploy",
                "--backup-root",
                str(backup_root),
                "--database",
                f"auth={source}",
            ]
        )
        == 0
    )

    manifest = backup_root / "manifest.json"
    assert manifest.exists()
    manifest_body = json.loads(manifest.read_text())
    assert manifest_body["reason"] == "predeploy"
    assert manifest_body["schema_version"] == 1
    assert manifest_body["entries"][0]["role"] == "auth"
    assert manifest_body["entries"][0]["integrity_check"] == "ok"

    assert main(["ops", "sqlite-verify-backup", "--manifest", str(manifest)]) == 0
    assert (
        main(
            [
                "ops",
                "sqlite-restore",
                "--manifest",
                str(manifest),
                "--target",
                f"auth={restored}",
            ]
        )
        == 0
    )
    assert _email_from(restored) == "user@example.test"


def test_sqlite_verify_cli_rejects_tampered_backup(tmp_path: Path) -> None:
    """The verifier fails closed when a backed-up database file changes."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backups"
    _make_user_db(source)
    assert (
        main(
            [
                "ops",
                "sqlite-backup",
                "--backup-root",
                str(backup_root),
                "--database",
                f"auth={source}",
            ]
        )
        == 0
    )
    manifest = backup_root / "manifest.json"
    backup_path = Path(json.loads(manifest.read_text())["entries"][0]["backup_path"])
    with backup_path.open("ab") as handle:
        handle.write(b"tamper")

    assert main(["ops", "sqlite-verify-backup", "--manifest", str(manifest)]) == 1


def test_sqlite_restore_cli_refuses_to_overwrite_without_replace(tmp_path: Path) -> None:
    """Restore requires an explicit replace flag before overwriting a database."""
    source = tmp_path / "auth.db"
    backup_root = tmp_path / "backups"
    target = tmp_path / "target.db"
    _make_user_db(source)
    _make_user_db(target)
    assert (
        main(
            [
                "ops",
                "sqlite-backup",
                "--backup-root",
                str(backup_root),
                "--database",
                f"auth={source}",
            ]
        )
        == 0
    )

    assert (
        main(
            [
                "ops",
                "sqlite-restore",
                "--manifest",
                str(backup_root / "manifest.json"),
                "--target",
                f"auth={target}",
            ]
        )
        == 1
    )


@pytest.mark.parametrize("settled", [False, True])
def test_backup_restores_native_audio_and_refuses_unknown_worker_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settled: bool
) -> None:
    """Restore encrypted native bytes through the CLI without recharging or inventing quiescence."""
    from fluctara.audio.synthesizer import AudioSynthesizer, BinauralParams, stereo_to_wav_bytes
    from fluctara.billing.resource_execution import (
        execute_resource,
        reconcile_resource,
        retrieve_resource,
    )
    from fluctara.billing.resource_ledger import ResourceConflict, ResourceIntent, ResourceLedger
    from fluctara.billing.resource_results import ResourceResults
    from fluctara.billing.resource_workers import resource_worker_guard
    from fluctara.db.field_seal import PHISealError

    key = "synthetic-backup-audio-key"
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", key)
    source, restored = tmp_path / "billing.db", tmp_path / "restored" / "billing.db"
    backup = tmp_path / "backup"
    engine = AudioSynthesizer(44100)
    left, right = engine.binaural(BinauralParams(), 2)
    wav = stereo_to_wav_bytes(left, right, 44100, 16)
    intent = ResourceIntent(
        "owner",
        "original",
        "audio_generations",
        "a" * 64,
        "technical-capacity.v1",
        "FREE",
        100,
        200,
        100,
    )
    ledger, results = ResourceLedger(str(source)), ResourceResults(str(source))
    try:
        with resource_worker_guard(str(source)) as identity:
            original = ledger.reserve(intent, now=110)
            worker = ledger.start("owner", original.operation_id, guard_identity=identity)
            assert worker is not None
            receipt = results.publish("owner", original.operation_id, worker, wav, "audio/wav")
            assert receipt.chunks > 1
            if settled:
                retrieve_resource(ledger, results, "owner", original.operation_id)
            waiting = ledger.reserve(
                ResourceIntent(
                    "owner",
                    "waiting",
                    "audio_generations",
                    "b" * 64,
                    "technical-capacity.v1",
                    "FREE",
                    100,
                    200,
                    100,
                ),
                now=111,
            )
            unknown = ledger.reserve(
                ResourceIntent(
                    "owner",
                    "unknown",
                    "audio_generations",
                    "c" * 64,
                    "technical-capacity.v1",
                    "FREE",
                    100,
                    200,
                    100,
                ),
                now=112,
            )
            assert ledger.start("owner", unknown.operation_id, guard_identity=identity)
    finally:
        results.close()
        ledger.close()
    assert (
        main(
            [
                "ops",
                "sqlite-backup",
                "--backup-root",
                str(backup),
                "--database",
                f"billing={source}",
            ]
        )
        == 0
    )
    manifest = backup / "manifest.json"
    assert main(["ops", "sqlite-verify-backup", "--manifest", str(manifest)]) == 0
    assert (
        main(
            [
                "ops",
                "sqlite-restore",
                "--manifest",
                str(manifest),
                "--target",
                f"billing={restored}",
            ]
        )
        == 0
    )
    assert not restored.with_name(restored.name + ".resource-workers.lock").exists()
    recovered_ledger = ResourceLedger(str(restored))
    recovered_results = ResourceResults(str(restored))
    try:
        assert recovered_ledger.get("owner", original.operation_id).status == (
            "succeeded" if settled else "started"
        )
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "different-synthetic-key")
        with pytest.raises(PHISealError):
            retrieve_resource(recovered_ledger, recovered_results, "owner", original.operation_id)
        assert recovered_ledger.used("owner", "audio_generations", 100, 200) == 3
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", key)
        output = retrieve_resource(
            recovered_ledger, recovered_results, "owner", original.operation_id
        )
        assert output.data == wav and output.operation.operation_id == original.operation_id

        def forbid_replacement() -> tuple[bytes, str]:
            """Fail if restored replay tries to compute replacement audio."""
            pytest.fail("Restored replay must return the original retained bytes")

        replay = execute_resource(
            recovered_ledger, recovered_results, intent, now=113, render=forbid_replacement
        )
        assert replay.data == wav
        assert (
            reconcile_resource(
                recovered_ledger, recovered_results, "owner", waiting.operation_id
            ).status
            == "released"
        )
        with pytest.raises(ResourceConflict, match="quiescence"):
            reconcile_resource(recovered_ledger, recovered_results, "owner", unknown.operation_id)
        assert recovered_ledger.get("owner", unknown.operation_id).status == "started"
        assert recovered_ledger.used("owner", "audio_generations", 100, 200) == 2
        with closing(sqlite3.connect(restored)) as db, db:
            assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (1,)
    finally:
        recovered_results.close()
        recovered_ledger.close()


def test_backup_restores_queued_render_request_and_resumes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queued request survives CLI backup and restore; only the original key can render it."""
    import time

    from fluctara.api.v1.audio import NoiseRequest
    from fluctara.api.v1.audio_render_queue import render_factory, render_failure
    from fluctara.billing.resource_dispatcher import ResourceDispatcher
    from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
    from fluctara.billing.resource_queue import ResourceQueue, request_digest
    from fluctara.billing.resource_results import ResourceResults

    key = "synthetic-backup-queue-key"
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", key)
    source, restored = tmp_path / "billing.db", tmp_path / "restored" / "billing.db"
    backup = tmp_path / "backup"
    request = {
        "schema": "audio-render.v1",
        "path": "/api/v1/audio/noise",
        "body": NoiseRequest.model_validate({"duration_s": 0.2, "sample_rate": 8000}).model_dump(
            mode="json"
        ),
    }
    ledger, queue = ResourceLedger(str(source)), ResourceQueue(str(source))
    try:
        queued = ledger.reserve(
            ResourceIntent(
                "owner",
                "queued",
                "audio_generations",
                request_digest(request),
                "technical-capacity.v1",
                "FREE",
                100,
                86500,
                100,
            ),
            now=110,
            within=queue.admission(request),
        )
    finally:
        queue.close()
        ledger.close()
    assert (
        main(
            [
                "ops",
                "sqlite-backup",
                "--backup-root",
                str(backup),
                "--database",
                f"billing={source}",
            ]
        )
        == 0
    )
    manifest = backup / "manifest.json"
    assert main(["ops", "sqlite-verify-backup", "--manifest", str(manifest)]) == 0
    assert (
        main(
            [
                "ops",
                "sqlite-restore",
                "--manifest",
                str(manifest),
                "--target",
                f"billing={restored}",
            ]
        )
        == 0
    )

    def run_dispatcher(seconds: float) -> str:
        """Run a real dispatcher on the restored database and return the final status."""
        ledger = ResourceLedger(str(restored))
        results, queue = ResourceResults(str(restored)), ResourceQueue(str(restored))
        dispatcher = ResourceDispatcher(
            ledger,
            results,
            queue,
            renderer=render_factory(results),
            failure=render_failure,
            workers=1,
            poll_seconds=0.05,
        )
        dispatcher.start()
        try:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                if ledger.get("owner", queued.operation_id).status == "succeeded":
                    break
                time.sleep(0.05)
        finally:
            assert dispatcher.stop(120)
        try:
            return ledger.get("owner", queued.operation_id).status
        finally:
            if ledger.get("owner", queued.operation_id).status == "succeeded":
                assert results.read("owner", queued.operation_id)[1].startswith(b"RIFF")
            queue.close()
            results.close()
            ledger.close()

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "different-synthetic-key")
    assert run_dispatcher(0.5) == "reserved"
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", key)
    assert run_dispatcher(30) == "succeeded"
    with closing(sqlite3.connect(restored)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM resource_results").fetchone() == (1,)
        assert db.execute(
            "SELECT COUNT(*) FROM resource_queue WHERE request IS NOT NULL"
        ).fetchone() == (0,)
        assert db.execute(
            "SELECT COUNT(*) FROM resource_operations WHERE status='succeeded'"
        ).fetchone() == (1,)
