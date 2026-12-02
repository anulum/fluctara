# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Runtime Health Collectors
"""Database-pool and Studio export collectors projecting live state into Prometheus.

Keeps runtime health instrumentation decoupled from engine initialisation:
attaching to an existing SQLAlchemy ``QueuePool`` records checkout wait times,
checked-out connections and overflow count without modifying pool configuration,
and scraping ``/metrics`` refreshes point-in-time pool and export queue gauges
without lazily creating databases on an idle service.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from time import monotonic
from typing import TYPE_CHECKING, Any

from fluctara.telemetry.metrics import MetricsRegistry

if TYPE_CHECKING:
    from fastapi import FastAPI
    from sqlalchemy import Engine

    from fluctara.studio.export_lifecycle import StudioExportStores

_INSTRUMENTED_LOCK = threading.Lock()


def refresh_db_pool_metrics(engine: Engine | None, registry: MetricsRegistry) -> None:
    """Project current checked-out and overflow counts for a ``QueuePool`` engine."""
    if not registry.enabled or engine is None:
        return
    from sqlalchemy.pool import QueuePool

    pool = engine.pool
    if not isinstance(pool, QueuePool):
        return
    registry.set_db_pool_state(
        checked_out=int(pool.checkedout()),
        overflow=max(0, int(pool.overflow())),
    )


def instrument_db_engine(engine: Engine, registry: MetricsRegistry) -> Callable[[], None]:
    """Attach pool wait-time and checkout/checkin observers to a ``QueuePool`` engine.

    Returns an idempotent detach callback restoring the original pool method and
    removing SQLAlchemy event listeners. Non-``QueuePool`` engines (such as
    in-memory ``StaticPool`` or ``NullPool``) return a no-op detach callback.
    """
    from sqlalchemy import event
    from sqlalchemy.pool import QueuePool

    if not registry.enabled or not isinstance(engine.pool, QueuePool):
        return lambda: None

    pool = engine.pool
    pool_obj: Any = pool
    original_connect = pool.connect
    detached = False

    def _on_checkout(_dbapi_conn: Any, _conn_record: Any, _conn_proxy: Any) -> None:
        refresh_db_pool_metrics(engine, registry)

    def _on_checkin(_dbapi_conn: Any, _conn_record: Any) -> None:
        refresh_db_pool_metrics(engine, registry)

    def _timed_connect() -> Any:
        started = monotonic()
        try:
            return original_connect()
        finally:
            registry.observe_db_pool_wait(monotonic() - started)
            refresh_db_pool_metrics(engine, registry)

    event.listen(pool, "checkout", _on_checkout)
    event.listen(pool, "checkin", _on_checkin)
    pool_obj.connect = _timed_connect
    refresh_db_pool_metrics(engine, registry)

    def _detach() -> None:
        nonlocal detached
        if detached:
            return
        detached = True
        pool_obj.connect = original_connect
        event.remove(pool, "checkout", _on_checkout)
        event.remove(pool, "checkin", _on_checkin)

    return _detach


def export_worker_capacity(stores: StudioExportStores | None) -> int:
    """Return the concurrent export capacity of the bound Studio export worker.

    Parameters
    ----------
    stores : StudioExportStores or None
        The application's export stores, or ``None`` before any were opened.

    Returns
    -------
    int
        The worker runtime's ``max_concurrent_exports``, which is configured by
        ``FLUCTARA_STUDIO_EXPORT_WORKERS``. It is ``0`` while no worker is bound,
        because then nothing can execute an export.
    """
    if stores is None or stores.worker is None:
        return 0
    return stores.worker.runtime.max_concurrent_exports


def refresh_export_metrics(app: FastAPI, registry: MetricsRegistry) -> None:
    """Refresh Studio export queue depth and active/capacity worker gauges."""
    if not registry.enabled:
        return
    stores: StudioExportStores | None = getattr(app.state, "studio_export_stores", None)
    queued, active = stores.jobs.queue_counts() if stores is not None else (0, 0)
    registry.set_export_utilisation(
        queue_depth=queued,
        workers_active=active,
        workers_capacity=export_worker_capacity(stores),
    )


def refresh_runtime_metrics(app: FastAPI, registry: MetricsRegistry) -> None:
    """Attach DB pool instrumentation once when an engine exists and refresh runtime gauges."""
    if not registry.enabled:
        return
    from fluctara.db import engine as db_engine_module

    active_engine: Engine | None = db_engine_module._engine
    if active_engine is not None:
        with _INSTRUMENTED_LOCK:
            attached_id: int | None = getattr(app.state, "_metrics_db_engine_id", None)
            if attached_id != id(active_engine):
                prev_detach: Callable[[], None] | None = getattr(
                    app.state, "_metrics_db_detach", None
                )
                if prev_detach is not None:
                    prev_detach()
                app.state._metrics_db_detach = instrument_db_engine(active_engine, registry)
                app.state._metrics_db_engine_id = id(active_engine)
        refresh_db_pool_metrics(active_engine, registry)
    refresh_export_metrics(app, registry)
