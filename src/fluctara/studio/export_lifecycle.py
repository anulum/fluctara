# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Application-owned Studio export custody
"""Resume durable export work and retain reads when new admission is disabled."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from fastapi import FastAPI

from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.billing.resource_results import ResourceResults
from fluctara.config import billing_db_path
from fluctara.logging import get_logger
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.export_store import StudioExportStore
from fluctara.studio.export_worker import StudioExportWorker

logger = get_logger(__name__)
_open_lock = Lock()


@dataclass
class StudioExportStores:
    """Application-owned connections to the existing single billing authority."""

    ledger: ResourceLedger
    results: ResourceResults
    jobs: StudioExportStore
    worker: StudioExportWorker | None = None

    def close(self) -> None:
        """Close connections only after the owned worker has stopped."""
        for store in (self.jobs, self.results, self.ledger):
            store.close()


def open_studio_export_stores(app: FastAPI) -> StudioExportStores:
    """Open retained custody once without requiring or enabling render admission."""
    with _open_lock:
        existing: StudioExportStores | None = getattr(app.state, "studio_export_stores", None)
        if existing is not None:
            return existing
        path = billing_db_path()
        opened: list[ResourceLedger | ResourceResults | StudioExportStore] = []
        try:
            ledger = ResourceLedger(path)
            opened.append(ledger)
            results = ResourceResults(path)
            opened.append(results)
            jobs = StudioExportStore(path)
            opened.append(jobs)
        except BaseException:
            for store in reversed(opened):
                store.close()
            raise
        stores = StudioExportStores(ledger, results, jobs)
        app.state.studio_export_stores = stores
        return stores


def studio_export_worker(
    stores: StudioExportStores, runtime: StudioExportRuntime
) -> StudioExportWorker:
    """Bind the configured worker once; changing active execution storage requires restart."""
    with _open_lock:
        if stores.worker is None:
            stores.worker = StudioExportWorker(runtime, stores.ledger, stores.results, stores.jobs)
        elif stores.worker.runtime.model_dump(
            exclude={"admission_enabled", "audiovisual_enabled"}
        ) != runtime.model_dump(exclude={"admission_enabled", "audiovisual_enabled"}):
            raise ValueError("Active Studio export execution configuration changed")
        return stores.worker


def resume_studio_exports(app: FastAPI) -> None:
    """Resume earlier queued/started work, independently of new admission.

    Missing databases or export tables create no files. Invalid configuration is
    logged with a fixed event, leaving retained custody and other routes available.
    """
    path = billing_db_path()
    if path == ":memory:" or not Path(path).is_file():
        return
    try:
        with closing(
            sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
        ) as probe:
            present = probe.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='studio_export_jobs'"
            ).fetchone()
            if not present:
                return
            pending = probe.execute(
                "SELECT 1 FROM studio_export_jobs j JOIN resource_operations o USING(operation_id) "
                "WHERE o.status IN ('reserved','started') LIMIT 1"
            ).fetchone()
        if pending:
            stores = open_studio_export_stores(app)
            runtime = StudioExportRuntime.from_environment(path)
            studio_export_worker(stores, runtime).notify()
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        logger.exception("studio_export_resume_refused")


def stop_studio_exports(app: FastAPI) -> None:
    """Stop new dispatch and cancel only this controller's in-flight child before closing.

    Queued reservations and existing output survive shutdown. If confirmation exceeds
    ten seconds, connections remain open; independent child/encoder budgets still hold.
    """
    stores: StudioExportStores | None = getattr(app.state, "studio_export_stores", None)
    if stores is None:
        return
    if stores.worker is None or stores.worker.stop(cancel=True, timeout=10):
        stores.close()
        del app.state.studio_export_stores
    else:
        logger.warning("studio_export_shutdown_awaiting_quiescence")
