# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable Studio export state transitions
"""Exercise encrypted job custody with the real ledger, results and kernel guard."""

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pytest

from fluctara.audio.generator_streams import binaural_stream
from fluctara.billing.resource_ledger import ResourceConflict, ResourceIntent, ResourceLedger
from fluctara.billing.resource_results import ResourceResults, result_identity
from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.billing.resource_workers import resource_worker_guard
from fluctara.contracts.programme_passport import BuildOutput
from fluctara.contracts.studio_export import (
    ExportMasteringObservation,
    ExportRendererIdentity,
    ExportSettings,
    StudioExportManifest,
    StudioExportReceipt,
    studio_export_manifest_digest,
)
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.db.field_seal import PHISealCorruption, PHISealKeyUnset, seal
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.validation import normalize_studio_settings


@dataclass
class ExportStores:
    """Independent real connections to one synthetic durable billing database."""

    path: str
    ledger: ResourceLedger
    results: ResourceResults
    jobs: StudioExportStore


@pytest.fixture
def stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ExportStores]:
    """Own one isolated file store and close connections after each state transition case."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-studio-export-store")
    path = str(tmp_path / "billing.db")
    ledger, results, jobs = ResourceLedger(path), ResourceResults(path), StudioExportStore(path)
    ledger.technical_window("owner", now=110)
    ledger.technical_window("foreign", now=110)
    try:
        yield ExportStores(path, ledger, results, jobs)
    finally:
        jobs.close()
        results.close()
        ledger.close()


def manifest() -> StudioExportManifest:
    """Use the current generator schema to freeze a bounded actual binaural render."""
    content = StudioProjectContent.model_validate(
        {
            "title": "Private original export",
            "settings": {
                "generator": "binaural",
                "parameters": {
                    "duration_s": 0.1,
                    "carrier_hz": 220.0,
                    "beat_hz": 10.0,
                    "amplitude": 0.25,
                },
            },
        }
    )
    content = content.model_copy(update={"settings": normalize_studio_settings(content.settings)})
    return StudioExportManifest(
        project_id="studio-" + "a" * 32,
        revision=1,
        portable=portable_studio_document(content),
        settings=ExportSettings(),
        renderer=ExportRendererIdentity(
            source_sha256="b" * 64,
            dependency_sha256="c" * 64,
            toolchain={"python": "3.12.14"},
        ),
        sample_rate_hz=44100,
        frame_count=4410,
    )


def intent(
    value: StudioExportManifest, *, owner: str = "owner", key: str = "export"
) -> ResourceIntent:
    """Bind an exact input digest to a genuine finite resource reservation."""
    return ResourceIntent(
        owner,
        key,
        "exports",
        studio_export_manifest_digest(value),
        "technical-capacity.v1",
        "FREE",
        110,
        86510,
        50,
    )


def rendered_receipt(
    operation_id: str, value: StudioExportManifest
) -> tuple[bytes, StudioExportReceipt]:
    """Produce real generator WAV bytes and independently hash its PCM and artifact."""
    stream = binaural_stream(
        carrier_hz=220,
        beat_hz=10,
        amplitude=0.25,
        phase_offset=0,
        duration_s=0.1,
        sample_rate=44100,
        bit_depth=24,
    )
    audio = b"".join(stream.iter_bytes())
    return audio, StudioExportReceipt(
        manifest_sha256=studio_export_manifest_digest(value),
        canonical_pcm_sha256=hashlib.sha256(audio[44:]).hexdigest(),
        artifact=BuildOutput(
            asset_id=operation_id,
            filename=operation_id + ".wav",
            artifact_sha256=hashlib.sha256(audio).hexdigest(),
            byte_length=len(audio),
        ),
        media_type="audio/wav",
        sample_rate_hz=44100,
        frame_count=4410,
        master_bit_depth=24,
        codec="pcm_s24le",
        mastering=ExportMasteringObservation(sample_peak=0.25, clipped_samples=0),
    )


def test_atomic_input_replay_fifo_and_restart_preserve_original_custody(
    stores: ExportStores,
) -> None:
    """Reservation and sealed input survive reconnect while exact retries keep FIFO identity."""
    value = manifest()
    request = intent(value)
    original = stores.ledger.reserve(request, now=110, within=stores.jobs.admission(value))
    second = stores.ledger.reserve(
        intent(value, owner="foreign"), now=110, within=stores.jobs.admission(value)
    )
    assert [row.operation.operation_id for row in stores.jobs.pending(stores.ledger)] == [
        original.operation_id,
        second.operation_id,
    ]
    assert stores.jobs.job("owner", original.operation_id).state == "queued"
    with closing(sqlite3.connect(stores.path)) as db, db:
        ciphertext = db.execute(
            "SELECT manifest FROM studio_export_jobs WHERE operation_id=?", (original.operation_id,)
        ).fetchone()[0]
        assert ciphertext.startswith("phi1:")
        assert "Private original export" not in ciphertext
    other_ledger, other_jobs = ResourceLedger(stores.path), StudioExportStore(stores.path)
    try:
        replay = other_ledger.reserve(request, now=210, within=other_jobs.admission(value))
        assert replay.operation_id == original.operation_id
        assert other_jobs.manifest("owner", replay.operation_id) == value
        assert len(other_jobs.pending(other_ledger, limit=1)) == 1
        with pytest.raises(KeyError):
            other_jobs.job("foreign", original.operation_id)
    finally:
        other_jobs.close()
        other_ledger.close()
    with closing(sqlite3.connect(stores.path)) as db, db:
        assert (
            db.execute(
                "SELECT manifest FROM studio_export_jobs WHERE operation_id=?",
                (original.operation_id,),
            ).fetchone()[0]
            == ciphertext
        )


def test_queued_cancel_is_terminal_and_running_cancel_requires_worker_confirmation(
    stores: ExportStores,
) -> None:
    """Cancellation refunds only unstarted work or work its exact worker confirmed stopped."""
    value = manifest()
    queued = stores.ledger.reserve(intent(value), now=110, within=stores.jobs.admission(value))
    assert stores.jobs.prepared_receipt("owner", queued.operation_id) is None
    assert (
        stores.jobs.request_cancel(stores.ledger, "owner", queued.operation_id).state == "cancelled"
    )
    assert (
        stores.jobs.request_cancel(stores.ledger, "owner", queued.operation_id).state == "cancelled"
    )
    assert stores.jobs.pending(stores.ledger) == []
    running = stores.ledger.reserve(
        intent(value, key="running"), now=110, within=stores.jobs.admission(value)
    )
    with resource_worker_guard(stores.path) as identity:
        worker = stores.ledger.start("owner", running.operation_id, guard_identity=identity)
        assert worker is not None
        observed = stores.jobs.request_cancel(stores.ledger, "owner", running.operation_id)
        assert observed.state == "running" and observed.cancellation_requested
        assert stores.jobs.cancellation_requested("owner", running.operation_id)
        assert stores.ledger.usage("owner", "exports", now=110).started == 1
        stores.ledger.release(
            "owner",
            running.operation_id,
            worker=worker,
            within=stores.jobs.terminal_custody("cancelled"),
        )
    assert stores.jobs.job("owner", running.operation_id).state == "cancelled"


def test_queue_counts_report_queued_and_running_exports_and_drop_terminal_ones(
    stores: ExportStores,
) -> None:
    """Queue depth counts reserved jobs, activity counts started ones, and settled jobs leave."""
    value = manifest()
    assert stores.jobs.queue_counts() == (0, 0)
    queued = stores.ledger.reserve(
        intent(value, key="queued"), now=110, within=stores.jobs.admission(value)
    )
    running = stores.ledger.reserve(
        intent(value, key="running"), now=110, within=stores.jobs.admission(value)
    )
    stores.ledger.reserve(
        intent(value, owner="foreign"), now=110, within=stores.jobs.admission(value)
    )
    assert stores.jobs.queue_counts() == (3, 0)
    with resource_worker_guard(stores.path) as identity:
        worker = stores.ledger.start("owner", running.operation_id, guard_identity=identity)
        assert worker is not None
        assert stores.jobs.queue_counts() == (2, 1)
        stores.jobs.request_cancel(stores.ledger, "owner", running.operation_id)
        stores.ledger.release(
            "owner",
            running.operation_id,
            worker=worker,
            within=stores.jobs.terminal_custody("cancelled"),
        )
    assert stores.jobs.queue_counts() == (2, 0)
    assert stores.jobs.request_cancel(stores.ledger, "owner", queued.operation_id).state == (
        "cancelled"
    )
    assert stores.jobs.queue_counts() == (1, 0)


def test_prepared_output_is_immutable_private_until_settlement_and_survives_cancel(
    stores: ExportStores,
) -> None:
    """Real encrypted result publication precedes success; completed charges cannot be refunded."""
    value = manifest()
    operation = stores.ledger.reserve(intent(value), now=110, within=stores.jobs.admission(value))
    with resource_worker_guard(stores.path) as identity:
        worker = stores.ledger.start("owner", operation.operation_id, guard_identity=identity)
        assert worker is not None
        audio, receipt = rendered_receipt(operation.operation_id, value)
        with pytest.raises(ResourceConflict, match="admitted"):
            stores.jobs.prepare_receipt("owner", operation.operation_id, "0" * 32, receipt)
        stores.jobs.prepare_receipt("owner", operation.operation_id, worker, receipt)
        stores.jobs.prepare_receipt("owner", operation.operation_id, worker, receipt)
        assert stores.jobs.prepared_receipt("owner", operation.operation_id) == receipt
        assert stores.jobs.job("owner", operation.operation_id).receipt is None
        changed = StudioExportReceipt.model_validate(
            {
                **receipt.model_dump(mode="json"),
                "canonical_pcm_sha256": "0" * 64,
            }
        )
        with pytest.raises(ResourceConflict, match="different output"):
            stores.jobs.prepare_receipt("owner", operation.operation_id, worker, changed)
        result = stores.results.publish("owner", operation.operation_id, worker, audio, "audio/wav")
        stores.ledger.finish(
            "owner",
            operation.operation_id,
            worker,
            artifact=result_identity("owner", operation.operation_id),
            sha256=result.sha256,
        )
    completed = stores.jobs.request_cancel(stores.ledger, "owner", operation.operation_id)
    assert completed.state == "succeeded" and completed.receipt == receipt
    assert not completed.cancellation_requested
    assert stores.ledger.usage("owner", "exports", now=110).succeeded == 1
    assert stores.results.read("owner", operation.operation_id)[1] == audio


def test_confirmed_failure_and_missing_terminal_custody_are_distinct(stores: ExportStores) -> None:
    """Bound failure is reported as failed; unexplained releases refuse projection."""
    value = manifest()
    operation = stores.ledger.reserve(intent(value), now=110, within=stores.jobs.admission(value))
    worker = stores.ledger.start("owner", operation.operation_id)
    assert worker is not None
    stores.ledger.release(
        "owner",
        operation.operation_id,
        worker=worker,
        within=stores.jobs.terminal_custody("failed", "Export storage is unavailable"),
    )
    assert (
        stores.jobs.job("owner", operation.operation_id).failure == "Export storage is unavailable"
    )
    missing = stores.ledger.reserve(
        intent(value, key="unexplained"), now=110, within=stores.jobs.admission(value)
    )
    stores.ledger.release("owner", missing.operation_id)
    with pytest.raises(PHISealCorruption, match="terminal custody"):
        stores.jobs.job("owner", missing.operation_id)


@pytest.mark.parametrize("fault", ["digest", "resource", "key"])
def test_admission_refusal_rolls_back_both_job_and_quota(
    stores: ExportStores,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    """Wrong admission identity or missing encryption never leaves a charged orphan job."""
    value = manifest()
    request = intent(value)
    if fault == "digest":
        request = ResourceIntent(
            "owner", "bad", "exports", "0" * 64, "technical.v1", "FREE", 100, 200, 50
        )
    elif fault == "resource":
        request = ResourceIntent(
            "owner",
            "bad",
            "audio_generations",
            request.request_sha256,
            "technical.v1",
            "FREE",
            100,
            200,
            50,
        )
    else:
        monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY")
    with pytest.raises((ResourceConflict, PHISealKeyUnset)):
        stores.ledger.reserve(request, now=110, within=stores.jobs.admission(value))
    assert stores.jobs.pending(stores.ledger) == []
    assert stores.ledger.usage("owner", request.resource, now=110).reserved == 0


@pytest.mark.parametrize("fault", ["plaintext", "malformed", "wrong-key"])
def test_unreadable_input_is_not_rendered_or_refunded(
    stores: ExportStores,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    """Corrupt or unavailable input remains a visible custody refusal, never guessed work."""
    value = manifest()
    operation = stores.ledger.reserve(intent(value), now=110, within=stores.jobs.admission(value))
    if fault == "wrong-key":
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "different-synthetic-key")
    else:
        with closing(sqlite3.connect(stores.path)) as db, db:
            db.execute(
                "UPDATE studio_export_jobs SET manifest=? WHERE operation_id=?",
                ("{}" if fault == "plaintext" else seal("{}"), operation.operation_id),
            )
    with pytest.raises(PHISealCorruption):
        stores.jobs.job("owner", operation.operation_id)
    assert stores.ledger.get("owner", operation.operation_id).status == "reserved"


@pytest.mark.parametrize("fault", ["future", "altered"])
def test_unknown_job_schema_preserves_existing_custody(tmp_path: Path, fault: str) -> None:
    """A new or altered schema refuses initialization without rewriting durable rows."""
    path = str(tmp_path / "billing.db")
    StudioExportStore(path).close()
    with closing(sqlite3.connect(path)) as db, db:
        if fault == "future":
            db.execute("UPDATE schema_version SET version=2 WHERE component='studio-exports'")
        else:
            db.execute("ALTER TABLE studio_export_jobs ADD COLUMN unknown TEXT")
        before = list(db.iterdump())
    with pytest.raises(ResourceSchemaError):
        StudioExportStore(path)
    with closing(sqlite3.connect(path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert list(db.iterdump()) == before


def test_queue_and_failure_policy_bounds_are_enforced(stores: ExportStores) -> None:
    """Volatile storage, unbounded queue reads and contradictory failure reasons refuse."""
    with pytest.raises(ValueError, match="durable"):
        StudioExportStore(":memory:")
    for limit in (0, 101, True):
        with pytest.raises(ValueError):
            stores.jobs.pending(stores.ledger, limit=limit)
    with pytest.raises(ValueError):
        stores.jobs.terminal_custody("failed")
    with pytest.raises(ValueError):
        stores.jobs.terminal_custody("cancelled", "failure")
    for reason in ("", "x" * 257):
        with pytest.raises(ValueError):
            stores.jobs.terminal_custody("failed", reason)


def test_settlement_mismatch_does_not_bless_or_erase_existing_bytes(stores: ExportStores) -> None:
    """Wrong settlement metadata is visible as corrupt custody while actual output survives."""
    value = manifest()
    operation = stores.ledger.reserve(intent(value), now=110, within=stores.jobs.admission(value))
    worker = stores.ledger.start("owner", operation.operation_id)
    assert worker is not None
    audio, receipt = rendered_receipt(operation.operation_id, value)
    stores.jobs.prepare_receipt("owner", operation.operation_id, worker, receipt)
    stores.results.publish("owner", operation.operation_id, worker, audio, "audio/wav")
    stores.ledger.finish(
        "owner",
        operation.operation_id,
        worker,
        artifact=result_identity("owner", operation.operation_id),
        sha256="0" * 64,
    )
    with pytest.raises(PHISealCorruption, match="settlement"):
        stores.jobs.job("owner", operation.operation_id)
    assert stores.results.read("owner", operation.operation_id)[1] == audio
    assert stores.ledger.get("owner", operation.operation_id).status == "succeeded"


def test_terminal_custody_refuses_other_resources_and_missing_job_rows(
    stores: ExportStores,
) -> None:
    """A terminal callback cannot refund another resource or hide missing orchestration custody."""
    other = stores.ledger.reserve(
        ResourceIntent(
            "owner", "audio", "audio_generations", "0" * 64, "technical.v1", "FREE", 110, 86510, 50
        ),
        now=110,
    )
    with pytest.raises(ResourceConflict, match="Studio export"):
        stores.ledger.release(
            "owner",
            other.operation_id,
            within=stores.jobs.terminal_custody("failed", "Export failed"),
        )
    assert stores.ledger.get("owner", other.operation_id).status == "reserved"
    value = manifest()
    missing = stores.ledger.reserve(intent(value), now=110, within=stores.jobs.admission(value))
    with closing(sqlite3.connect(stores.path)) as db, db:
        db.execute("DELETE FROM studio_export_jobs WHERE operation_id=?", (missing.operation_id,))
    with pytest.raises(ResourceConflict, match="missing"):
        stores.ledger.release(
            "owner",
            missing.operation_id,
            within=stores.jobs.terminal_custody("failed", "Export failed"),
        )
    assert stores.ledger.get("owner", missing.operation_id).status == "reserved"


def test_cancellation_requested_enforces_owner_and_resource_isolation(
    stores: ExportStores,
) -> None:
    """Lightweight cancellation reads preserve owner and resource isolation."""
    value = manifest()
    operation = stores.ledger.reserve(intent(value), now=110, within=stores.jobs.admission(value))
    assert stores.jobs.cancellation_requested("owner", operation.operation_id) is False
    with pytest.raises(KeyError):
        stores.jobs.cancellation_requested("foreign", operation.operation_id)
    with pytest.raises(KeyError):
        stores.jobs.cancellation_requested("owner", "0" * 32)
    other = stores.ledger.reserve(
        ResourceIntent(
            "owner",
            "audio-other",
            "audio_generations",
            "0" * 64,
            "technical.v1",
            "FREE",
            110,
            86510,
            50,
        ),
        now=110,
    )
    with pytest.raises(KeyError):
        stores.jobs.cancellation_requested("owner", other.operation_id)
