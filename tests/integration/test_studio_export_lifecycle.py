# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real Studio application lifecycle and finite shutdown
"""Resume original durable jobs and preserve connections until real worker exit."""

import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from types import FrameType

import pytest
from fastapi import FastAPI

from fluctara.billing.resource_schema import ResourceSchemaError
from fluctara.studio.export_lifecycle import (
    StudioExportStores,
    open_studio_export_stores,
    resume_studio_exports,
    stop_studio_exports,
    studio_export_worker,
)
from tests.integration.test_studio_export_worker import WorkerStores, admitted
from tests.integration.test_studio_export_worker import stores as stores


@pytest.mark.parametrize(
    "state", ["missing", "memory", "no-jobs", "empty-jobs", "invalid-database"]
)
def test_resume_without_owned_work_creates_no_export_storage(
    state: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing, unrelated, idle or unreadable custody never invents a worker or render folder."""
    app = FastAPI()
    path = tmp_path / "billing.db"
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", ":memory:" if state == "memory" else str(path))
    if state == "invalid-database":
        path.write_bytes(b"not a SQLite billing database")
    elif state == "no-jobs":
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE unrelated (value TEXT)")
    elif state == "empty-jobs":
        opened = open_studio_export_stores(app)
        assert opened.worker is None
        stop_studio_exports(app)
    before = path.read_bytes() if path.exists() else None
    resume_studio_exports(app)
    stop_studio_exports(app)
    assert not hasattr(app.state, "studio_export_stores")
    assert (path.read_bytes() if path.exists() else None) == before
    assert not (tmp_path / "exports").exists()


@pytest.mark.parametrize("component", ["resource-results", "studio-export-attempts"])
def test_constructor_failure_closes_prior_connections_without_mutating_custody(
    component: str, stores: WorkerStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Future result/job components refuse construction without leaking a write transaction."""
    path = stores.runtime.billing_path
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", path)
    app = FastAPI()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE schema_version SET version=2 WHERE component=?", (component,))
        before = list(db.iterdump())
    with pytest.raises(ResourceSchemaError):
        open_studio_export_stores(app)
    assert not hasattr(app.state, "studio_export_stores")
    with closing(sqlite3.connect(path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert list(db.iterdump()) == before


def test_admission_pause_resumes_original_job_and_active_configuration_cannot_drift(
    stores: WorkerStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A restarted application completes its original reservation while refusing new admission."""
    operation = admitted(stores)
    app = FastAPI()
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", stores.runtime.billing_path)
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", stores.runtime.export_root)
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORTS_ENABLED", "false")
    try:
        resume_studio_exports(app)
        opened = open_studio_export_stores(app)
        assert open_studio_export_stores(app) is opened
        assert opened.worker is not None and not opened.worker.runtime.admission_enabled
        assert (
            studio_export_worker(
                opened, opened.worker.runtime.model_copy(update={"admission_enabled": True})
            )
            is opened.worker
        )
        with pytest.raises(ValueError, match="configuration changed"):
            studio_export_worker(
                opened, opened.worker.runtime.model_copy(update={"job_seconds": 16})
            )
        deadline = time.monotonic() + 120
        while (
            opened.jobs.job("owner", operation).state in {"queued", "running"}
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        assert opened.jobs.job("owner", operation).state == "succeeded"
        assert opened.ledger.usage("owner", "exports", now=100).succeeded == 1
    finally:
        # A stop that is not confirmed within its ten seconds leaves the stores open.
        deadline = time.monotonic() + 120
        while hasattr(app.state, "studio_export_stores") and time.monotonic() < deadline:
            stop_studio_exports(app)
    assert not hasattr(app.state, "studio_export_stores")
    assert stores.results.read("owner", operation)[1].startswith(b"RIFF")


def test_invalid_resume_configuration_keeps_original_job_available_for_later_resume(
    stores: WorkerStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malformed configured root logs refusal, preserves capacity and starts no process."""
    operation = admitted(stores)
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", stores.runtime.billing_path)
    monkeypatch.setenv("FLUCTARA_STUDIO_EXPORT_ROOT", "relative-path-is-invalid")
    app = FastAPI()
    resume_studio_exports(app)
    opened = open_studio_export_stores(app)
    assert opened.worker is None
    assert opened.jobs.job("owner", operation).state == "queued"
    stop_studio_exports(app)
    assert stores.ledger.usage("owner", "exports", now=100).reserved == 1


@pytest.mark.parametrize("cancel", [False, True])
def test_shutdown_deadline_keeps_connections_live_during_real_sqlite_contention(
    stores: WorkerStores,
    cancel: bool,
) -> None:
    """Actual write contention cannot hold the stop condition lock beyond its join budget."""
    operation = admitted(stores)
    app = FastAPI()
    opened = StudioExportStores(stores.ledger, stores.results, stores.jobs, stores.worker)
    app.state.studio_export_stores = opened
    block = sqlite3.connect(stores.runtime.billing_path)
    block.execute("BEGIN IMMEDIATE")
    try:
        assert stores.worker.notify()
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            frames = list(sys._current_frames().values())
            blocked = False
            for active in frames:
                frame: FrameType | None = active
                while frame is not None:
                    if frame.f_code.co_name == "record_studio_export_attempt":
                        blocked = True
                        break
                    frame = frame.f_back
            if blocked:
                break
            time.sleep(0.01)
        else:
            pytest.fail("Real controller never entered its blocked launch transaction")
        started = time.monotonic()
        if cancel:
            stop_studio_exports(app)
            assert time.monotonic() - started < 120
        else:
            assert not stores.worker.stop(cancel=False, timeout=0.05)
            assert time.monotonic() - started < 120
        assert app.state.studio_export_stores is opened
        assert stores.jobs.job("owner", operation).state == "queued"
        assert stores.ledger.usage("owner", "exports", now=100).reserved == 1
    finally:
        block.rollback()
        block.close()
    # Joining again cannot withdraw an earlier cancellation request.
    assert stores.worker.stop(cancel=False, timeout=60)
    assert stores.jobs.job("owner", operation).state == ("cancelled" if cancel else "failed")
    stop_studio_exports(app)
    assert not hasattr(app.state, "studio_export_stores")
