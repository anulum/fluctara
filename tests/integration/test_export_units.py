# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable export units through the real routes
"""Only successful deliverable exports consume an export unit; personal-data exports never do.

Owner decision 2026-09-13 (PAY-03 G1). Every request passes the real application stack and
the real SQLite resource ledger; nothing in the accounting path is replaced.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.requests import Request

from fluctara.api.v1 import cgmreports, export_accounting
from fluctara.api.v1.export_accounting import (
    EXPORT_RESOURCE,
    ExportAdmission,
    admit_export,
    settle_export,
)
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.config import billing_db_path
from fluctara.middleware.quota_manager import RESOURCE_QUOTAS
from fluctara.privacy.registry import notice_version_for

pytestmark = pytest.mark.usefixtures("enterprise_client")

OWNER = "test_enterprise_user"


@pytest.fixture(autouse=True)
def _biometric_choice_given(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The CGM export takes glucose readings, so the test account holds the biometric choice."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    get_rights_store().record_grant(
        OWNER,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    yield
    reset_rights_store()


def _usage() -> tuple[int, int, int]:
    """Reserved, started and succeeded export units of the test account right now."""
    ledger = ResourceLedger(billing_db_path())
    try:
        usage = ledger.usage(OWNER, EXPORT_RESOURCE, now=int(time.time()))
        return usage.reserved, usage.started, usage.succeeded
    finally:
        ledger.close()


def _readings() -> list[dict[str, Any]]:
    """Ten CGM readings in the compat report's input shape."""
    now = datetime.now(UTC)
    return [
        {"timestamp": (now - timedelta(minutes=5 * i)).isoformat(), "glucose_mg_dl": 110 + i}
        for i in range(10)
    ]


@pytest.fixture
def client(render_client: TestClient) -> Iterator[TestClient]:
    """An authenticated client with isolated billing storage and the demo billing engine."""
    yield render_client


def test_personal_data_exports_and_reads_consume_no_unit(client: TestClient) -> None:
    """A data subject's own export and every read leave the export allowance untouched."""
    for path in (
        "/api/v1/data/export",
        "/api/v3/data/export",
        "/api/v1/reporting/types",
        "/api/v1/reporting/reports",
        "/api/v2/research-export/formats",
        "/api/v2/cgm-report/status",
    ):
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
    assert _usage() == (0, 0, 0)


@pytest.mark.parametrize(
    ("path", "body", "params"),
    [
        ("/api/v2/cgm-report/generate-from-data", _readings(), {"format": "json"}),
        ("/api/v1/cgm/export/csv", {"readings": [{"value_mg_dl": 110, "timestamp": "t"}]}, {}),
        (
            "/api/v2/research-export/export",
            {
                "format": "json",
                "data_types": ["sessions"],
                "deidentification_level": "full",
                "data": {"sessions": []},
            },
            {},
        ),
    ],
)
def test_each_successful_deliverable_export_settles_one_unit(
    client: TestClient, path: str, body: object, params: dict[str, str]
) -> None:
    """Report generation, research exports, CGM reports and CSV exports settle one unit each."""
    first = client.post(path, json=body, params=params)
    assert first.status_code == 200, first.text
    assert _usage() == (0, 0, 1)
    assert client.post(path, json=body, params=params).status_code == 200
    assert _usage() == (0, 0, 2)


def test_report_requests_cost_nothing(client: TestClient) -> None:
    """Report records carry no document, so neither a request nor a schedule run is charged."""
    assert (
        client.post(
            "/api/v1/reporting/reports", json={"report_type": "gdpr", "title": "Quarterly"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "Quarterly"},
        ).status_code
        == 200
    )
    template = client.get("/api/v3/reporting/templates").json()["templates"][0]["key"]
    schedule = client.post(
        "/api/v3/reporting/schedules",
        json={"template_key": template, "tenant_id": "tenant", "frequency": "monthly"},
    )
    assert schedule.status_code == 200, schedule.text
    run = client.post(f"/api/v3/reporting/schedules/{schedule.json()['schedule_id']}/run")
    assert run.status_code == 200
    assert run.json()["content_status"] == "not_generated"
    assert _usage() == (0, 0, 0)


def test_a_failed_research_export_releases_its_unit(client: TestClient) -> None:
    """An export refused by the handler costs nothing."""
    refused = client.post("/api/v2/research-export/export", json={"format": "xml", "data": {}})
    assert refused.status_code == 400
    assert _usage() == (0, 0, 0)


def test_an_async_export_that_raises_releases_its_unit(
    render_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server error inside the async CSV export returns the unit."""
    client = TestClient(render_client.app, raise_server_exceptions=False)
    client.headers.update(render_client.headers)

    class _FailingBuilder:
        """A report builder whose export fails inside the charged handler."""

        def export_csv(self, readings: object) -> str:
            """Fail the export."""
            raise RuntimeError("export failed")

    monkeypatch.setattr(cgmreports, "_get_cgm", _FailingBuilder)
    failed = client.post("/api/v1/cgm/export/csv", json={"readings": [{"value_mg_dl": 100}]})
    assert failed.status_code == 500
    assert _usage() == (0, 0, 0)


def test_an_exhausted_allowance_is_refused_before_the_export_runs(client: TestClient) -> None:
    """At the tier's allowance the export answers 429 with the window's reset and runs nothing."""
    ledger = ResourceLedger(billing_db_path())
    try:
        now = int(time.time())
        start, end = ledger.technical_window(OWNER, now=now)
        allowance = RESOURCE_QUOTAS["enterprise"][EXPORT_RESOURCE]
        ledger.reserve(
            ResourceIntent(
                OWNER,
                "earlier-exports",
                EXPORT_RESOURCE,
                f"{0:064x}",
                "export-units.v1",
                "ENTERPRISE",
                start,
                end,
                allowance,
                units=allowance,
            ),
            now=now,
        )
    finally:
        ledger.close()
    before = client.get("/api/v2/research-export/formats").json()

    refused = client.post(
        "/api/v2/research-export/export",
        json={
            "format": "json",
            "data_types": ["sessions"],
            "deidentification_level": "full",
            "data": {"sessions": []},
        },
    )

    assert (refused.status_code, refused.json()) == (
        429,
        {"detail": "Resource operation capacity exhausted"},
    )
    assert 0 < int(refused.headers["retry-after"]) <= 86_400
    assert client.get("/api/v2/research-export/formats").json() == before


def test_unavailable_accounting_storage_refuses_with_503(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the ledger cannot be opened the export is refused rather than run uncharged."""
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("file", encoding="utf-8")
    monkeypatch.setattr(export_accounting, "billing_db_path", lambda: str(blocker / "billing.db"))
    refused = client.post("/api/v1/cgm/export/csv", json={"readings": [{"value_mg_dl": 100}]})
    assert refused.status_code == 503
    assert refused.json()["detail"] == "Export accounting storage is unavailable"


def test_an_error_response_returned_by_a_handler_releases_the_unit(client: TestClient) -> None:
    """A handler that returns an error response instead of raising is not charged."""
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/cgm/export/csv",
            "headers": [],
            "app": client.app,
            "state": {"user_id": OWNER},
        }
    )
    request.state.user_id = OWNER
    admission: ExportAdmission = admit_export(request, "/api/v1/cgm/export/csv")
    assert _usage() == (0, 1, 0)
    settle_export(admission, JSONResponse({"detail": "invalid"}, status_code=422))
    assert _usage() == (0, 0, 0)

    json_admission = admit_export(request, "/api/v2/research-export/export")
    assert _usage() == (0, 1, 0)
    settle_export(json_admission, {"records": [1, 2]})
    assert _usage() == (0, 0, 1)
    with closing(sqlite3.connect(billing_db_path())) as conn, conn:
        digest = conn.execute(
            "SELECT artifact_sha256 FROM resource_operations WHERE operation_id = ?",
            (json_admission.operation_id,),
        ).fetchone()
    assert digest == (hashlib.sha256(b'{"records":[1,2]}').hexdigest(),)


def test_export_refuses_a_reservation_already_claimed_in_storage(client: TestClient) -> None:
    """A conflicting persisted claim cannot authorise a second delivery or settlement."""
    assert _usage() == (0, 0, 0)
    with closing(sqlite3.connect(billing_db_path())) as db, db:
        db.execute(
            "CREATE TRIGGER competing_claim AFTER INSERT ON resource_operations "
            "BEGIN UPDATE resource_operations SET status='started',worker='other-worker' "
            "WHERE operation_id=NEW.operation_id; END"
        )
    response = client.post(
        "/api/v1/cgm/export/csv", json={"readings": [{"value_mg_dl": 110, "timestamp": "t"}]}
    )
    assert response.status_code == 409, response.text
    assert "Export unit could not be started" in response.text
    assert _usage() == (0, 1, 0)
