# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Service Health Metrics Integration Tests
"""Real-surface tests for RED, WebSocket, export-queue, DB-pool, and cardinality-bounded metrics."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool, StaticPool
from starlette.websockets import WebSocketDisconnect

from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.contracts.studio_export import (
    ExportRendererIdentity,
    ExportSettings,
    StudioExportManifest,
    studio_export_manifest_digest,
)
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.db import engine as db_engine_module
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.studio.export_lifecycle import open_studio_export_stores, studio_export_worker
from fluctara.studio.export_runtime import StudioExportRuntime
from fluctara.studio.export_store import STUDIO_EXPORT_RESOURCE
from fluctara.studio.validation import normalize_studio_settings
from fluctara.telemetry import (
    MetricsRegistry,
    instrument_db_engine,
    refresh_db_pool_metrics,
    refresh_export_metrics,
    refresh_runtime_metrics,
)
from fluctara.telemetry import metrics as metrics_module
from fluctara.telemetry.metrics import (
    DB_POOL_CHECKED_OUT,
    DB_POOL_OVERFLOW,
    DB_POOL_WAIT_SECONDS,
    EXPORT_QUEUE_DEPTH,
    EXPORT_WORKERS_ACTIVE,
    EXPORT_WORKERS_CAPACITY,
    METHOD_OTHER_LABEL,
    REQUESTS_TOTAL,
    ROUTE_OVERFLOW_LABEL,
    WS_CONNECTIONS_ACTIVE,
    WS_DROPPED_MESSAGES_TOTAL,
)


def _sample_value(text_body: str, prefix: str) -> float:
    """Parse one Prometheus exposition line starting with ``prefix``."""
    for line in text_body.splitlines():
        if line.startswith(prefix):
            return float(line.rsplit(" ", 1)[1])
    raise AssertionError(f"Metric line starting with {prefix!r} not found")


def test_metrics_disabled_degrades_all_new_collectors_to_noop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """When prometheus-client is absent, every new metric method and collector safely no-ops."""
    monkeypatch.setattr(metrics_module, "HAS_PROMETHEUS", False)
    registry = MetricsRegistry()
    assert registry.enabled is False
    assert registry.inc_ws_connections("/ws/group") == "/ws/group"
    registry.dec_ws_connections("/ws/group")
    registry.inc_ws_dropped_messages("/ws/group", 3)
    registry.inc_ws_dropped_messages("/ws/group", 0)
    registry.set_export_utilisation(queue_depth=2, workers_active=1, workers_capacity=1)
    registry.set_db_pool_state(checked_out=1, overflow=0)
    registry.observe_db_pool_wait(0.05)

    eng = create_engine(sqlite_url_for_path(tmp_path / "disabled.db"), poolclass=QueuePool)
    try:
        detach = instrument_db_engine(eng, registry)
        detach()
        refresh_db_pool_metrics(eng, registry)
    finally:
        eng.dispose()
    app = create_app()
    refresh_export_metrics(app, registry)
    refresh_runtime_metrics(app, registry)


def test_metrics_registry_cardinality_cap_and_validation() -> None:
    """Route and WebSocket label cardinality stops at ``max_routes`` by folding into overflow."""
    with pytest.raises(ValueError, match="max_routes"):
        MetricsRegistry(max_routes=0)

    registry = MetricsRegistry(max_routes=2)
    for idx in range(10):
        registry.observe(method="GET", route=f"/r/{idx}", status=200, duration_s=0.005)
    # Re-observing an already tracked route stays on its own label.
    registry.observe(method="GET", route="/r/0", status=200, duration_s=0.005)

    # Same bounding applies to WebSocket endpoints and drop counters.
    lbl0 = registry.inc_ws_connections("/ws/a")
    lbl1 = registry.inc_ws_connections("/ws/b")
    lbl_over = registry.inc_ws_connections("/ws/c")
    assert (lbl0, lbl1, lbl_over) == ("/ws/a", "/ws/b", ROUTE_OVERFLOW_LABEL)
    registry.dec_ws_connections(lbl0)
    registry.dec_ws_connections(lbl1)
    registry.dec_ws_connections(lbl_over)
    registry.inc_ws_dropped_messages("/ws/a", 0)
    registry.inc_ws_dropped_messages("/ws/a", 4)
    registry.inc_ws_dropped_messages("/ws/z", 2)

    body = registry.exposition()[0].decode()
    assert f'{REQUESTS_TOTAL}{{method="GET",route="/r/0",status="200"}} 2.0' in body
    assert f'{REQUESTS_TOTAL}{{method="GET",route="/r/1",status="200"}} 1.0' in body
    assert (
        f'{REQUESTS_TOTAL}{{method="GET",route="{ROUTE_OVERFLOW_LABEL}",status="200"}} 8.0' in body
    )
    assert "/r/2" not in body
    assert f'{WS_DROPPED_MESSAGES_TOTAL}{{endpoint="/ws/a"}} 4.0' in body
    assert f'{WS_DROPPED_MESSAGES_TOTAL}{{endpoint="{ROUTE_OVERFLOW_LABEL}"}} 2.0' in body


def test_db_pool_instrumentation_measures_checked_out_overflow_and_wait(tmp_path: Path) -> None:
    """Real SQLAlchemy QueuePool traffic updates checked_out, overflow and wait histogram."""
    registry = MetricsRegistry()
    # Non-QueuePool (StaticPool) safely no-ops.
    mem_engine = create_engine("sqlite://", poolclass=StaticPool)
    try:
        noop_detach = instrument_db_engine(mem_engine, registry)
        refresh_db_pool_metrics(mem_engine, registry)
        noop_detach()
    finally:
        mem_engine.dispose()

    engine = create_engine(
        sqlite_url_for_path(tmp_path / "pool.db"),
        connect_args={"check_same_thread": False},
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=1,
        pool_timeout=120.0,
    )
    detach = instrument_db_engine(engine, registry)
    try:
        conn1 = engine.connect()
        conn2 = engine.connect()
        try:
            during = registry.exposition()[0].decode()
            assert _sample_value(during, f"{DB_POOL_CHECKED_OUT} ") == 2.0
            assert _sample_value(during, f"{DB_POOL_OVERFLOW} ") == 1.0

            # Hold pool full while a third thread waits 60 ms for conn2 to return.
            waited_ok: list[bool] = []

            def _borrow() -> None:
                with engine.connect() as c3:
                    c3.execute(text("SELECT 1"))
                    waited_ok.append(True)

            worker = threading.Thread(target=_borrow)
            worker.start()
            time.sleep(0.06)
            conn2.close()
            worker.join(timeout=120)
            assert waited_ok == [True]
        finally:
            conn1.close()

        refresh_db_pool_metrics(engine, registry)
        after = registry.exposition()[0].decode()
        assert _sample_value(after, f"{DB_POOL_CHECKED_OUT} ") == 0.0
        assert _sample_value(after, f"{DB_POOL_OVERFLOW} ") == 0.0
        assert _sample_value(after, f"{DB_POOL_WAIT_SECONDS}_count ") >= 3.0
        assert _sample_value(after, f"{DB_POOL_WAIT_SECONDS}_sum ") >= 0.04
    finally:
        detach()
        # Calling detach twice is idempotent.
        detach()
        engine.dispose()


def test_metrics_endpoint_tracks_ws_connections_export_queue_and_db_pool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Real app ``/metrics`` reflects live WS connections, export queue depth and ORM pool state."""
    monkeypatch.setenv("FLUCTARA_METRICS_ENABLED", "1")
    monkeypatch.setenv(
        "FLUCTARA_PHI_ENCRYPTION_KEY", "ZmZmZmZmZmZmZmZmZmZmZmZmZmZmZmZmZmZmZmZmZmY="
    )
    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(tmp_path / "app.db"))
    db_engine_module.init_db(sqlite_url_for_path(tmp_path / "app.db"))
    app = create_app()
    token = create_token("metrics-ws-user", _AUTH_SECRET)

    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        # 1. Idle scrape reports zero export backlog and no capacity before a worker is bound.
        idle = client.get("/metrics")
        assert idle.status_code == 200
        assert _sample_value(idle.text, f"{EXPORT_QUEUE_DEPTH} ") == 0.0
        assert _sample_value(idle.text, f"{EXPORT_WORKERS_ACTIVE} ") == 0.0
        assert _sample_value(idle.text, f"{EXPORT_WORKERS_CAPACITY} ") == 0.0

        # 2. Bind the real worker with three slots -> capacity follows its runtime setting.
        stores = open_studio_export_stores(app)
        studio_export_worker(
            stores,
            StudioExportRuntime(
                billing_path=str(tmp_path / "billing.db"),
                export_root=str(tmp_path / "exports"),
                max_concurrent_exports=3,
            ),
        )
        bound = client.get("/metrics")
        assert _sample_value(bound.text, f"{EXPORT_WORKERS_CAPACITY} ") == 3.0

        # 3. Enqueue one real durable Studio export reservation -> queue depth moves to 1.
        content = StudioProjectContent.model_validate(
            {
                "title": "Metrics queue depth check",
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
        content = content.model_copy(
            update={"settings": normalize_studio_settings(content.settings)}
        )
        manifest = StudioExportManifest(
            project_id="studio-" + "a" * 32,
            revision=1,
            portable=portable_studio_document(content),
            settings=ExportSettings(),
            renderer=ExportRendererIdentity(
                source_sha256="b" * 64,
                dependency_sha256="c" * 64,
                toolchain={"python": "3.14.10"},
            ),
            sample_rate_hz=44100,
            frame_count=4410,
        )
        ledger: ResourceLedger = stores.ledger
        ledger.reserve(
            ResourceIntent(
                "metrics-ws-user",
                "metrics-idem-1",
                STUDIO_EXPORT_RESOURCE,
                studio_export_manifest_digest(manifest),
                "technical-capacity.v1",
                "FREE",
                110,
                86510,
                50,
            ),
            now=110,
            within=stores.jobs.admission(manifest),
        )
        queued_resp = client.get("/metrics")
        assert queued_resp.status_code == 200
        assert _sample_value(queued_resp.text, f"{EXPORT_QUEUE_DEPTH} ") == 1.0

        # 4. Open a real /ws/group socket -> active WS gauge rises to 1, returns to 0 on close.
        with client.websocket_connect(f"/ws/group?token={token}") as ws:
            ws.send_json({"action": "ping", "t0": 1})
            assert ws.receive_json()["type"] == "pong"
            during_ws = client.get("/metrics")
            assert (
                _sample_value(during_ws.text, f'{WS_CONNECTIONS_ACTIVE}{{endpoint="/ws/group"}} ')
                == 1.0
            )
        after_ws = client.get("/metrics")
        assert (
            _sample_value(after_ws.text, f'{WS_CONNECTIONS_ACTIVE}{{endpoint="/ws/group"}} ') == 0.0
        )

        # 5. Re-initialising DB engine cleanly swaps the attached collector without leaks.
        eng2 = create_engine(
            sqlite_url_for_path(tmp_path / "app2.db"),
            connect_args={"check_same_thread": False},
            poolclass=QueuePool,
        )
        monkeypatch.setattr(db_engine_module, "_engine", eng2)
        swapped = client.get("/metrics")
        assert swapped.status_code == 200
        eng2.dispose()
        # Also verify refresh_runtime_metrics safely skips DB pool when no engine is active.
        monkeypatch.setattr(db_engine_module, "_engine", None)
        no_engine_resp = client.get("/metrics")
        assert no_engine_resp.status_code == 200
        # Clean detach stored on app.state.
        detach_fn: Any = getattr(app.state, "_metrics_db_detach", None)
        if detach_fn is not None:
            detach_fn()


def test_unknown_http_methods_share_one_bounded_label(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Arbitrary method tokens on the real app fold into ``OTHER`` instead of new series."""
    monkeypatch.setenv("FLUCTARA_METRICS_ENABLED", "1")
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(tmp_path / "app.db"))
    db_engine_module.init_db(sqlite_url_for_path(tmp_path / "app.db"))
    app = create_app()
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        for method in ("BREW", "PROPFIND", "PURGE"):
            assert client.request(method, "/health").status_code == 405
        assert client.get("/health").status_code == 200
        body = client.get("/metrics").text

    request_lines = [line for line in body.splitlines() if line.startswith(REQUESTS_TOTAL + "{")]
    assert not [line for line in request_lines if "BREW" in line or "PROPFIND" in line]
    assert not [line for line in request_lines if "PURGE" in line]
    assert (
        _sample_value(
            body, f'{REQUESTS_TOTAL}{{method="{METHOD_OTHER_LABEL}",route="/health",status="405"}} '
        )
        == 3.0
    )
    get_line = f'{REQUESTS_TOTAL}{{method="GET",route="/health",status="200"}} '
    assert _sample_value(body, get_line) == 1.0


def test_unmatched_websocket_path_leaves_no_endpoint_series(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A WebSocket path that matches no route is refused without creating a gauge series."""
    monkeypatch.setenv("FLUCTARA_METRICS_ENABLED", "1")
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(tmp_path / "app.db"))
    db_engine_module.init_db(sqlite_url_for_path(tmp_path / "app.db"))
    app = create_app()
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        for path in ("/ws/no-such-endpoint", "/ws/group/extra/segments"):
            with pytest.raises(WebSocketDisconnect), client.websocket_connect(path) as ws:
                ws.receive_json()
        body = client.get("/metrics").text

    gauge_prefix = WS_CONNECTIONS_ACTIVE + "{"
    gauge_lines = [line for line in body.splitlines() if line.startswith(gauge_prefix)]
    assert gauge_lines == []
