# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual bounded Studio export execution
"""Decode real worker output and exercise cancellation and durable recovery."""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_results import ResourceResults
from fluctara.billing.resource_workers import ResourceWorkersBusy, resource_worker_guard
from fluctara.contracts.studio_export import (
    ExportFormat,
    ExportSettings,
    StudioExportManifest,
    studio_export_manifest_digest,
)
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_recovery import recover_studio_export
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.export_worker import StudioExportWorker
from fluctara.studio.validation import normalize_studio_settings


@dataclass
class WorkerStores:
    """Real caller-owned connections and one finite process controller."""

    runtime: StudioExportRuntime
    ledger: ResourceLedger
    results: ResourceResults
    jobs: StudioExportStore
    worker: StudioExportWorker


@pytest.fixture
def stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[WorkerStores]:
    """Own isolated Samsung storage and stop the controller before closing stores."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-export-process-key")
    runtime = StudioExportRuntime(
        billing_path=str(tmp_path / "billing.db"),
        export_root=str(tmp_path / "exports"),
        job_seconds=15,
    )
    ledger = ResourceLedger(runtime.billing_path)
    results = ResourceResults(runtime.billing_path)
    jobs = StudioExportStore(runtime.billing_path)
    worker = StudioExportWorker(runtime, ledger, results, jobs)
    ledger.technical_window("owner", now=100)
    try:
        yield WorkerStores(runtime, ledger, results, jobs, worker)
    finally:
        assert worker.stop(cancel=True, timeout=120)
        jobs.close()
        results.close()
        ledger.close()


def admitted(
    stores: WorkerStores,
    *,
    key: str = "actual-export",
    format_name: ExportFormat = "wav",
    duration: float = 0.2,
    renderer_changed: bool = False,
) -> str:
    """Reserve an original normalized revision through the real atomic custody callback."""
    content = StudioProjectContent.model_validate(
        {
            "title": "Actual process render",
            "settings": {
                "generator": "binaural",
                "parameters": {
                    "duration_s": duration,
                    "carrier_hz": 220.0,
                    "beat_hz": 10.0,
                    "amplitude": 0.25,
                },
            },
        }
    )
    content = content.model_copy(update={"settings": normalize_studio_settings(content.settings)})
    encoder, _ = stores.runtime.codec_paths(format_name)
    renderer = studio_renderer_identity(ffmpeg=encoder if format_name != "wav" else None)
    if renderer_changed:
        renderer = renderer.model_copy(update={"source_sha256": "0" * 64})
    manifest = StudioExportManifest(
        project_id="studio-" + "a" * 32,
        revision=1,
        portable=portable_studio_document(content),
        settings=ExportSettings(format=format_name),
        renderer=renderer,
        sample_rate_hz=44100,
        frame_count=int(duration * 44100),
    )
    operation = stores.ledger.reserve(
        ResourceIntent(
            "owner",
            key,
            "exports",
            studio_export_manifest_digest(manifest),
            "technical-capacity.v1",
            "FREE",
            100,
            86500,
            10,
        ),
        now=100,
        within=stores.jobs.admission(manifest),
    )
    return operation.operation_id


@pytest.mark.parametrize("format_name", ["wav", "flac", "mp3"])
def test_real_worker_retains_decodable_output_and_exact_original_receipt(
    stores: WorkerStores, format_name: ExportFormat
) -> None:
    """Each genuine codec preserves rate, stereo and decoded frames under encrypted custody."""
    operation = admitted(stores, format_name=format_name)
    assert stores.worker.run_once()
    job = stores.jobs.job("owner", operation)
    assert job.state == "succeeded" and job.receipt is not None
    retained, data = stores.results.read("owner", operation)
    assert retained.sha256 == hashlib.sha256(data).hexdigest()
    assert job.receipt.artifact.artifact_sha256 == retained.sha256
    decoded, rate = sf.read(BytesIO(data), dtype="float64", always_2d=True)
    assert rate == 44100 and decoded.shape == (8820, 2)
    assert np.isfinite(decoded).all()
    assert np.max(np.abs(decoded)) > 0.2
    before = stores.jobs.manifest("owner", operation)
    assert stores.jobs.request_cancel(stores.ledger, "owner", operation).state == "succeeded"
    assert stores.jobs.manifest("owner", operation) == before
    assert not stores.worker.run_once()
    assert stores.ledger.usage("owner", "exports", now=100).succeeded == 1


def test_repeated_input_keeps_pcm_digest_and_exact_retry_does_not_dispatch(
    stores: WorkerStores,
) -> None:
    """Different deliberate operations repeat PCM; same-intent retry reuses original bytes."""
    first = admitted(stores)
    assert stores.worker.run_once()
    assert admitted(stores) == first
    assert not stores.worker.run_once()
    second = admitted(stores, key="repeat-original")
    assert stores.worker.run_once()
    first_receipt = stores.jobs.job("owner", first).receipt
    second_receipt = stores.jobs.job("owner", second).receipt
    assert first_receipt is not None and second_receipt is not None
    assert first_receipt.canonical_pcm_sha256 == second_receipt.canonical_pcm_sha256
    assert first_receipt.artifact.artifact_sha256 == second_receipt.artifact.artifact_sha256


def test_changed_renderer_refuses_before_writing_and_refunds_only_confirmed_failure(
    stores: WorkerStores,
) -> None:
    """An unavailable frozen implementation preserves prior files and refuses regeneration."""
    stores.runtime.prepare_storage()
    previous = Path(stores.runtime.export_root) / "prior-owner-file"
    previous.write_bytes(b"existing custody")
    operation = admitted(stores, renderer_changed=True)
    assert stores.worker.run_once()
    job = stores.jobs.job("owner", operation)
    assert job.state == "failed" and job.failure is not None
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0
    assert stores.ledger.usage("owner", "exports", now=100).started == 0
    assert not (Path(stores.runtime.export_root) / operation).exists()
    assert previous.read_bytes() == b"existing custody"


def test_running_cancel_requires_real_process_exit(stores: WorkerStores) -> None:
    """Stop a genuine long generator child and release only its confirmed stopped job."""
    operation = admitted(stores, duration=300.0)
    assert stores.worker.notify()
    deadline = time.monotonic() + 120
    while stores.jobs.job("owner", operation).state == "queued" and time.monotonic() < deadline:
        time.sleep(0.01)
    job = stores.jobs.job("owner", operation)
    assert job.state == "running"
    requested = stores.jobs.request_cancel(stores.ledger, "owner", operation)
    assert requested.cancellation_requested
    assert stores.worker.stop(cancel=True, timeout=120)
    assert stores.jobs.job("owner", operation).state == "cancelled"
    assert stores.ledger.usage("owner", "exports", now=100).started == 0
    assert not stores.worker.notify()


def test_recovery_refuses_live_worker_and_recovers_same_abandoned_admission(
    stores: WorkerStores,
) -> None:
    """Actual kernel ownership, rather than elapsed time, decides confirmed abandoned work."""
    operation = admitted(stores)
    with resource_worker_guard(stores.runtime.billing_path) as guard:
        assert stores.ledger.start("owner", operation, guard_identity=guard) is not None
        with pytest.raises(ResourceWorkersBusy):
            recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation)
        assert stores.jobs.started(stores.ledger)[0].operation_id == operation
    job = recover_studio_export(stores.ledger, stores.results, stores.jobs, "owner", operation)
    assert job.state == "failed"
    assert stores.jobs.started(stores.ledger) == []
    assert not stores.worker.run_once()


def _child_pids() -> set[int]:
    """Observe this test process's actual thread-owned child identities from the kernel."""
    result: set[int] = set()
    for task in Path("/proc/self/task").iterdir():
        try:
            result.update(int(value) for value in (task / "children").read_text().split())
        except FileNotFoundError:
            continue  # A finished thread disappeared during the read-only observation.
    return result


def test_recovery_lock_keeps_work_queued_without_launching_children(stores: WorkerStores) -> None:
    """Repeated notifications retain one blocked controller and resume original work.

    Parameters
    ----------
    stores : WorkerStores
        Original admitted operation, actual recovery lease and process controller.
    """
    operation = admitted(stores)
    before = _child_pids()
    with resource_worker_guard(stores.runtime.billing_path, exclusive=True):
        assert stores.worker.notify()
        controllers = {
            thread.ident
            for thread in threading.enumerate()
            if thread.name == "studio-export-controller"
        }
        assert len(controllers) == 1 and stores.worker.notify()
        assert {
            thread.ident
            for thread in threading.enumerate()
            if thread.name == "studio-export-controller"
        } == controllers
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            assert _child_pids() <= before, "Export child launched despite live exclusive recovery"
            assert stores.jobs.job("owner", operation).state == "queued"
            time.sleep(0.02)
    deadline = time.monotonic() + stores.runtime.job_seconds
    while stores.jobs.job("owner", operation).state == "queued" and time.monotonic() < deadline:
        time.sleep(0.01)
    while stores.jobs.job("owner", operation).state == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
    assert stores.jobs.job("owner", operation).state == "succeeded"
