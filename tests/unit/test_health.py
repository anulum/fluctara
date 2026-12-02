# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Health
"""Tests for the /health endpoint (expanded with subsystem checks)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

import fluctara.db.engine as engine_module
import fluctara.ops.service_health as health_module
from fluctara.ops.service_health import service_health, service_health_report, uptime_seconds
from tests.unit._module_copy import fresh_copy


def test_health_returns_ok(client: Any) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "status" in data
    assert "version" in data


def test_health_has_api_field(client: Any) -> None:
    resp = client.get("/health")
    data = resp.json()
    assert data.get("api") == "ok"


def test_health_has_database_field(client: Any) -> None:
    resp = client.get("/health")
    data = resp.json()
    assert "database" in data


def test_health_is_degraded_when_the_database_cannot_be_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_engine() -> Any:
        raise RuntimeError("no database configured")

    monkeypatch.setattr(engine_module, "get_engine", _no_engine)
    checks = service_health()
    assert checks["database"] == "unavailable"
    assert checks["status"] == "degraded"
    assert checks["api"] == "ok"


def test_health_report_adds_the_observation_time_and_uptime() -> None:
    report = service_health_report()
    assert report["timestamp"]
    assert report["uptime_seconds"] >= 0
    assert report["uptime_seconds"] <= uptime_seconds()


def test_health_reports_the_commit_in_the_release_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = tmp_path / "DEPLOYED_SHA"
    record.write_text("c" * 40 + "\n", encoding="ascii")

    started = fresh_copy(
        health_module, monkeypatch, environment={"FLUCTARA_RELEASE_RECORD": str(record)}
    )
    record.write_text("d" * 40 + "\n", encoding="ascii")

    # The record is read when the process starts; a later rewrite is a later process's release.
    assert started.service_health()["release"] == "c" * 40
    assert started.service_health_report()["release"] == "c" * 40


@pytest.mark.parametrize(
    "content",
    [b"", b"c" * 39, b"C" * 40, b"c" * 41, b"not a commit\n", b"\xff" * 40],
    ids=["empty", "short", "uppercase", "long", "text", "not-ascii"],
)
def test_a_malformed_release_record_reports_unrecorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes
) -> None:
    record = tmp_path / "DEPLOYED_SHA"
    record.write_bytes(content)

    started = fresh_copy(
        health_module, monkeypatch, environment={"FLUCTARA_RELEASE_RECORD": str(record)}
    )

    assert started.service_health()["release"] == "unrecorded"


def test_a_missing_release_record_reports_unrecorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = fresh_copy(
        health_module,
        monkeypatch,
        environment={"FLUCTARA_RELEASE_RECORD": str(tmp_path / "DEPLOYED_SHA")},
    )

    assert started.service_health()["release"] == "unrecorded"


def test_without_a_configured_path_the_record_is_read_from_the_tree_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLUCTARA_RELEASE_RECORD", raising=False)
    root_record = Path(health_module.__file__).resolve().parents[3] / "DEPLOYED_SHA"
    assert (root_record.parent / "pyproject.toml").is_file()

    started = fresh_copy(health_module, monkeypatch)

    text = root_record.read_text(encoding="ascii").strip() if root_record.is_file() else ""
    expected = text if re.fullmatch(r"[0-9a-f]{40}", text) else "unrecorded"
    assert started.service_health()["release"] == expected


def test_the_health_route_reports_the_release(client: Any) -> None:
    release = client.get("/health").json()["release"]

    assert release == "unrecorded" or (
        len(release) == 40 and set(release) <= set("0123456789abcdef")
    )


def test_probe_connect_args_sets_short_timeouts_per_backend() -> None:
    """Health probe connect arguments bound connect wait for SQLite, PostgreSQL, and others."""
    from sqlalchemy.engine import make_url

    sqlite_args = health_module._probe_connect_args(make_url("sqlite:///tmp/a.db"), 1.0)
    assert sqlite_args == {"check_same_thread": False, "timeout": 1.0}

    pg_args = health_module._probe_connect_args(
        make_url("postgresql://user:pass@127.0.0.1:5432/fluctara"), 0.4
    )
    assert pg_args == {"connect_timeout": 1}

    other_args = health_module._probe_connect_args(make_url("mysql://localhost/db"), 1.0)
    assert other_args == {}


def test_database_state_supports_in_memory_static_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    """In-memory SQLite engines (StaticPool) probe cleanly through engine.connect()."""
    import sqlalchemy

    mem = sqlalchemy.create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    monkeypatch.setattr(engine_module, "get_engine", lambda: mem)
    try:
        assert health_module.database_state() == "ok"
    finally:
        mem.dispose()
