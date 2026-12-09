# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operational Observability API Tests
"""Operator auth, fault paging, dashboard truth and migration journeys."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, OperationalObservationRecord, OperationalPageRecord
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.migration_support import REVERSIBLE_HEAD

NOW = datetime(2026, 8, 9, 1, 45, tzinfo=UTC)
API = "/api/v1/operations"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@pytest.fixture()
def app_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Any, TestClient, Any]]:
    monkeypatch.setenv("FLUCTARA_OPERATIONS_ENABLED", "true")
    monkeypatch.setenv("FLUCTARA_OPERATIONS_OWNER_ID", "operations-owner")
    monkeypatch.setenv("FLUCTARA_OPERATIONS_RETENTION_DAYS", "30")
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "operator")
    monkeypatch.setenv("FLUCTARA_METRICS_ENABLED", "1")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(engine)

    def override_db() -> Iterator[Any]:
        with Session() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token('operator', _AUTH_SECRET)}"
    try:
        yield app, client, Session
    finally:
        client.close()
        app.dependency_overrides.clear()
        engine.dispose()


def _failure(key: str = "webhook.failure.1") -> dict[str, object]:
    return {
        "idempotency_key": key,
        "domain": "webhook",
        "signal": "failed",
        "severity": "critical",
        "outcome": "failed",
        "correlation_sha256": _digest("webhook-incident"),
        "trace_sha256": _digest("trace-webhook"),
        "occurred_at": NOW.isoformat(),
    }


def test_operator_fault_pages_once_and_dashboard_matches_durable_state(
    app_client: tuple[Any, TestClient, Any],
) -> None:
    """Injected failures produce one page and one durable dashboard incident."""

    app, client, _ = app_client
    first = client.post(f"{API}/observations", json=_failure())
    assert first.status_code == 201
    replay = client.post(f"{API}/observations", json=_failure())
    assert replay.status_code == 201
    assert replay.json() == first.json()
    conflict = _failure() | {"correlation_sha256": _digest("different-incident")}
    refused = client.post(f"{API}/observations", json=conflict)
    assert (refused.status_code, refused.json()) == (
        409,
        {"detail": "observation idempotency key is bound to different content"},
    )
    second = client.post(f"{API}/observations", json=_failure("webhook.failure.2"))
    assert second.status_code == 201
    assert second.json()["alert_id"] == first.json()["alert_id"]
    metrics = app.state.metrics.exposition()[0].decode()
    assert (
        'fluctara_operational_signals_total{domain="webhook",outcome="failed",signal="failed"} '
        "2.0" in metrics
    )
    assert (
        'fluctara_operational_alerts_opened_total{domain="webhook",severity="critical"} 1.0'
        in metrics
    )

    alerts = client.get(f"{API}/alerts")
    assert alerts.status_code == 200
    assert len(alerts.json()) == 1
    assert alerts.json()[0]["occurrence_count"] == 2
    assert alerts.json()[0]["page_state"] == "pending"
    dashboard = client.get(f"{API}/dashboard")
    assert dashboard.status_code == 200
    webhook = next(item for item in dashboard.json()["domains"] if item["domain"] == "webhook")
    assert webhook == {
        "domain": "webhook",
        "observations": 2,
        "failures": 2,
        "open_alerts": 1,
        "pending_pages": 1,
        "projections": 0,
        "projected_count": 0,
        "last_observed_at": NOW.isoformat().replace("+00:00", "Z"),
    }

    resolved = client.post(
        f"{API}/alerts/{first.json()['alert_id']}/resolve",
        json={"resolved_at": (NOW + timedelta(minutes=1)).isoformat()},
    )
    assert resolved.status_code == 200
    assert resolved.json()["state"] == "resolved"
    assert resolved.json()["page_state"] == "acknowledged"
    missing = client.post(
        f"{API}/alerts/op-alert-00000000000000000000000000000000/resolve",
        json={"resolved_at": NOW.isoformat()},
    )
    assert (missing.status_code, missing.json()) == (
        404,
        {"detail": "operational alert not found"},
    )


def test_reconciliation_repairs_projection_and_dashboard_truth(
    app_client: tuple[Any, TestClient, Any],
) -> None:
    """Operator reconciliation is replay-safe and dashboard counts equal facts."""

    _, client, _ = app_client
    payload = {
        "idempotency_key": "reconcile.downloads.1",
        "replace_domains": ["entitlement", "download"],
        "facts": [
            {
                "domain": "entitlement",
                "projection_key_sha256": _digest("active-entitlements"),
                "state_sha256": _digest("entitlement-state"),
                "observed_count": 4,
                "observed_at": NOW.isoformat(),
            },
            {
                "domain": "download",
                "projection_key_sha256": _digest("completed-downloads"),
                "state_sha256": _digest("download-state"),
                "observed_count": 7,
                "observed_at": NOW.isoformat(),
            },
        ],
    }
    first = client.post(f"{API}/reconcile", json=payload)
    assert first.status_code == 200
    assert first.json()["repaired"] == 2
    assert client.post(f"{API}/reconcile", json=payload).json() == first.json()
    conflicting = {
        "idempotency_key": "reconcile.downloads.1",
        "replace_domains": ["entitlement", "download"],
        "facts": [
            {
                "domain": "entitlement",
                "projection_key_sha256": _digest("active-entitlements"),
                "state_sha256": _digest("entitlement-state"),
                "observed_count": 99,
                "observed_at": NOW.isoformat(),
            }
        ],
    }
    reused = client.post(f"{API}/reconcile", json=conflicting)
    assert (reused.status_code, reused.json()) == (
        409,
        {"detail": "reconciliation idempotency key is bound to different content"},
    )

    dashboard = client.get(f"{API}/dashboard").json()["domains"]
    entitlement = next(item for item in dashboard if item["domain"] == "entitlement")
    download = next(item for item in dashboard if item["domain"] == "download")
    assert (entitlement["projections"], entitlement["projected_count"]) == (1, 4)
    assert (download["projections"], download["projected_count"]) == (1, 7)


def test_auth_privacy_disable_and_retention_boundaries(
    app_client: tuple[Any, TestClient, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only operators can use the disabled-by-default closed contract."""

    _, operator, _ = app_client
    unprivileged = TestClient(operator.app)
    unprivileged.headers["Authorization"] = f"Bearer {create_token('member', _AUTH_SECRET)}"
    assert unprivileged.get(f"{API}/dashboard").status_code == 403
    raw = _failure() | {"user_id": "raw-person", "payload": "secret"}
    assert operator.post(f"{API}/observations", json=raw).status_code == 422
    created = operator.post(f"{API}/observations", json=_failure())
    assert created.status_code == 201
    assert "raw-person" not in created.text and "secret" not in created.text
    retention = operator.post(
        f"{API}/retention",
        json={"cutoff": (datetime.now(UTC) + timedelta(days=31)).isoformat(), "limit": 1},
    )
    assert retention.status_code == 200 and retention.json()["removed"] == 1

    def dashboard_refusal() -> tuple[int, Any]:
        response = operator.get(f"{API}/dashboard")
        return response.status_code, response.json()

    # The control plane is operator-only, so its configuration diagnostics are the
    # caller's own business and are named as written.
    monkeypatch.setenv("FLUCTARA_OPERATIONS_ENABLED", "false")
    assert dashboard_refusal() == (503, {"detail": "Operational control plane is disabled"})
    monkeypatch.setenv("FLUCTARA_OPERATIONS_ENABLED", "true")
    monkeypatch.delenv("FLUCTARA_OPERATIONS_OWNER_ID")
    assert dashboard_refusal() == (503, {"detail": "Operational control plane is not configured"})
    monkeypatch.setenv("FLUCTARA_OPERATIONS_OWNER_ID", "operations-owner")
    monkeypatch.setenv("FLUCTARA_OPERATIONS_RETENTION_DAYS", "invalid")
    assert dashboard_refusal() == (503, {"detail": "Invalid operational retention policy"})
    monkeypatch.setenv("FLUCTARA_OPERATIONS_OWNER_ID", "bad\nowner")
    assert dashboard_refusal() == (503, {"detail": "Invalid operational owner configuration"})
    monkeypatch.setenv("FLUCTARA_OPERATIONS_OWNER_ID", "operations-owner")
    monkeypatch.setenv("FLUCTARA_OPERATIONS_RETENTION_DAYS", "0")
    assert dashboard_refusal() == (
        503,
        {"detail": "operational retention_days must be between 1 and 365"},
    )
    unprivileged.close()


def test_storage_corruption_and_retention_failure_return_sanitised_503(
    app_client: tuple[Any, TestClient, Any],
) -> None:
    """Durable-state corruption and delete failure never leak or partially purge."""

    _, client, session_factory = app_client
    created = client.post(f"{API}/observations", json=_failure("storage.failure"))
    assert created.status_code == 201
    with session_factory() as db:
        page = db.scalar(
            select(OperationalPageRecord).where(
                OperationalPageRecord.alert_id == created.json()["alert_id"]
            )
        )
        assert page is not None
        db.delete(page)
        db.commit()
    alerts = client.get(f"{API}/alerts")
    assert alerts.status_code == 503
    assert alerts.json() == {"detail": "Operational control-plane failure"}

    with session_factory() as db:
        before = int(db.scalar(select(func.count()).select_from(OperationalObservationRecord)) or 0)
        db.execute(
            text(
                "CREATE TRIGGER reject_observation_delete "
                "BEFORE DELETE ON operational_observations "
                "BEGIN SELECT RAISE(ABORT, 'retention rejected'); END"
            )
        )
        db.commit()
    retention = client.post(
        f"{API}/retention",
        json={"cutoff": (datetime.now(UTC) + timedelta(days=31)).isoformat(), "limit": 10},
    )
    assert retention.status_code == 503
    assert retention.json() == {"detail": "Operational control-plane failure"}
    with session_factory() as db:
        after = int(db.scalar(select(func.count()).select_from(OperationalObservationRecord)) or 0)
        assert after == before
        db.execute(text("DROP TRIGGER reject_observation_delete"))
        db.commit()


def test_operational_migration_upgrade_downgrade_reupgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round-trip the exact SQLite target without migrating a real ambient database."""

    ambient_url = sqlite_url_for_path(tmp_path / "ambient.db")
    monkeypatch.setenv("FLUCTARA_DB_URL", ambient_url)
    database = tmp_path / "operations.db"
    url = sqlite_url_for_path(database)
    repo_root = Path(__file__).resolve().parents[2]
    config = Config(str(repo_root / "alembic.ini"))
    config.set_main_option("script_location", str(repo_root / "src/fluctara/db/migrations"))
    # ConfigParser interpolates "%"; an escaped path delimiter in the URL must be doubled.
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.attributes["fluctara_explicit_database_url"] = url
    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(url)
    assert {
        "operational_observations",
        "operational_alerts",
        "operational_pages",
        "operational_projections",
        "operational_reconciliations",
    }.issubset(inspect(engine).get_table_names())
    engine.dispose()
    command.downgrade(config, "a3b4c5d6e7f8")
    engine = create_engine(url)
    assert "operational_observations" not in inspect(engine).get_table_names()
    engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(url)
    assert "operational_observations" in inspect(engine).get_table_names()
    engine.dispose()
    ambient_engine = create_engine(ambient_url)
    assert inspect(ambient_engine).get_table_names() == []
    ambient_engine.dispose()
