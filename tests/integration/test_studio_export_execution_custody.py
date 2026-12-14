# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual execution and publication custody races
"""Exercise public worker execution with real kernel leases, native PCM and encrypted results."""

import signal
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.billing.resource_workers import ResourceWorkerGuard, inheritable_resource_worker_guard
from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.studio.export_recovery import recover_studio_export
from fluctara.studio.export_render import StudioExportRenderError
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.export_worker_execute import execute_studio_export
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores

# Worker execution owns SIGALRM; retain pytest's configured deadline on its thread timer.
pytestmark = pytest.mark.timeout(method="thread")


@pytest.fixture
def execution_guard(stores: WorkerStores) -> Iterator[ResourceWorkerGuard]:
    """Hold genuine export custody and restore the runner's signal handler after execution.

    Parameters
    ----------
    stores : WorkerStores
        Real caller-owned ledger, encrypted stores and finite runtime.

    Yields
    ------
    ResourceWorkerGuard
        Actual inheritable exclusive export descriptor accepted by public execution.
    """
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)
    previous = signal.getsignal(signal.SIGALRM)
    with inheritable_resource_worker_guard(
        stores.runtime.billing_path + ".studio-export", exclusive=True
    ) as guard:
        try:
            yield guard
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)


def test_cancel_between_owner_resolution_and_dispatch_does_not_start_work(
    stores: WorkerStores, execution_guard: ResourceWorkerGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real queued cancellation wins before the ledger grants a worker credential.

    Parameters
    ----------
    stores : WorkerStores
        Real queued operation and caller-owned custody.
    execution_guard : ResourceWorkerGuard
        Actual export lease.
    monkeypatch : pytest.MonkeyPatch
        Restores public owner resolution after the interleaved cancellation.
    """
    operation = admitted(stores)
    original = StudioExportStore.dispatch_owner

    def cancelled_owner(jobs: StudioExportStore, operation_id: str) -> str:
        """Resolve the real owner, then cancel that original queued operation.

        Parameters
        ----------
        jobs : StudioExportStore
            Real execution-owned database connection.
        operation_id : str
            Original admitted identity.

        Returns
        -------
        str
            Original owner whose cancelled operation cannot acquire a worker.
        """
        owner = original(jobs, operation_id)
        assert jobs.request_cancel(stores.ledger, owner, operation_id).state == "cancelled"
        return owner

    monkeypatch.setattr(StudioExportStore, "dispatch_owner", cancelled_owner)
    execute_studio_export(stores.runtime, operation, execution_guard.descriptor)
    assert stores.jobs.job("owner", operation).state == "cancelled"
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 0
    assert not (Path(stores.runtime.export_root) / operation).exists()


def test_cooperative_deadline_refuses_when_external_code_disarms_the_process_alarm(
    stores: WorkerStores, execution_guard: ResourceWorkerGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Measure real elapsed time after a negative alarm mutation, before further DSP work.

    Parameters
    ----------
    stores : WorkerStores
        Original admitted native generator and billing custody.
    execution_guard : ResourceWorkerGuard
        Actual export descriptor.
    monkeypatch : pytest.MonkeyPatch
        Restores public input checking after the negative external alarm mutation.
    """
    operation = admitted(stores)
    runtime = stores.runtime.model_copy(update={"job_seconds": 1})
    original = StudioExportRuntime.check_input

    def delayed_input(runtime: StudioExportRuntime, manifest: StudioExportManifest) -> None:
        """Validate genuine input before disarming its alarm and waiting past its deadline.

        Parameters
        ----------
        runtime : StudioExportRuntime
            Actual finite execution configuration.
        manifest : StudioExportManifest
            Original frozen input checked by the genuine validator.
        """
        original(runtime, manifest)
        assert signal.getitimer(signal.ITIMER_REAL)[0] > 0
        signal.setitimer(signal.ITIMER_REAL, 0)
        time.sleep(1.1)

    monkeypatch.setattr(StudioExportRuntime, "check_input", delayed_input)
    with pytest.raises(StudioExportRenderError, match="execution budget elapsed"):
        execute_studio_export(runtime, operation, execution_guard.descriptor)
    assert not (Path(runtime.export_root) / operation).exists()
    assert stores.ledger.usage("owner", "exports", now=100).started == 1
    assert (
        recover_studio_export(
            stores.ledger,
            stores.results,
            stores.jobs,
            "owner",
            operation,
            export_guard=execution_guard,
        ).state
        == "failed"
    )


@pytest.mark.parametrize("component", ["result-budget", "job-schema"])
def test_failed_store_construction_preserves_original_queued_custody(
    stores: WorkerStores,
    execution_guard: ResourceWorkerGuard,
    monkeypatch: pytest.MonkeyPatch,
    component: str,
) -> None:
    """Real configuration/schema refusal closes partial connections without starting a job.

    Parameters
    ----------
    stores : WorkerStores
        Original queued input and valid caller-owned connections.
    execution_guard : ResourceWorkerGuard
        Actual export lease.
    monkeypatch : pytest.MonkeyPatch
        Restores the negative result storage budget configuration.
    component : str
        Reject result configuration or an actual unsupported Studio schema version.
    """
    operation = admitted(stores)
    if component == "result-budget":
        monkeypatch.setenv("FLUCTARA_RESOURCE_STORAGE_BYTES", "0")
        error: type[ValueError] | type[ResourceSchemaError] = ValueError
    else:
        with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
            db.execute("UPDATE schema_version SET version=99 WHERE component='studio-exports'")
        error = ResourceSchemaError
    try:
        with pytest.raises(error):
            execute_studio_export(stores.runtime, operation, execution_guard.descriptor)
    finally:
        if component == "job-schema":
            with closing(sqlite3.connect(stores.runtime.billing_path)) as db, db:
                db.execute("UPDATE schema_version SET version=1 WHERE component='studio-exports'")
    assert stores.jobs.job("owner", operation).state == "queued"
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 1
    assert not (Path(stores.runtime.export_root) / operation).exists()
