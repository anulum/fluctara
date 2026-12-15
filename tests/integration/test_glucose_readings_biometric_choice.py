# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A glucose reading travels in the body and needs the biometric choice
"""The glucose adaptation takes its reading in the request body and needs the biometric choice.

``GET /api/v1/cgm/adaptation?glucose_mg_dl=…`` put the reading in the URL, where proxies and
access logs keep it; the operation is now ``POST`` and the ``GET`` answers 405. Without a
reading it still answers 501 and needs no choice. The supplied-readings CGM report needs the
choice too, and a refusal charges no export unit.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.export_accounting import EXPORT_RESOURCE
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.config import billing_db_path
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_ADAPTATION = "/api/v1/cgm/adaptation"
_REPORT = "/api/v2/cgm-report/generate-from-data"


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _grant(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def _refused_for_the_choice(response: Any) -> bool:
    detail = response.json()["detail"]
    return response.status_code == 403 and (detail["purpose"], detail["reason"]) == (
        "PUR-BIOMETRIC",
        "missing_grant",
    )


def test_the_reading_no_longer_travels_in_the_query_string() -> None:
    """The query-string form is gone; only the body form exists."""
    client = _as("glucose-query")
    assert client.get(_ADAPTATION, params={"glucose_mg_dl": 120}).status_code == 405


def test_without_a_reading_the_rule_needs_no_choice() -> None:
    """No reading means nothing biometric arrives, so the 501 answer stands without a choice."""
    assert _as("glucose-none").post(_ADAPTATION, json={}).status_code == 501


def test_a_reading_needs_the_choice_and_is_classified_with_it() -> None:
    """Without the choice the reading is refused; with it the range and action come back."""
    reading = {"glucose_mg_dl": 62.0, "trend": "falling"}
    assert _refused_for_the_choice(_as("glucose-adapt").post(_ADAPTATION, json=reading))
    _grant("glucose-adapt")
    answer = _as("glucose-adapt").post(_ADAPTATION, json=reading).json()
    assert (answer["glucose_range"], answer["protocol_action"]) == ("below_range", "pause")
    assert answer["source"] == "caller_supplied"


def _readings() -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    return [
        {"timestamp": (now - timedelta(minutes=5 * k)).isoformat(), "glucose_mg_dl": 110 + k}
        for k in range(10)
    ]


def _export_units(owner: str) -> int:
    ledger = ResourceLedger(billing_db_path())
    try:
        usage = ledger.usage(owner, EXPORT_RESOURCE, now=int(time.time()))
        return usage.reserved + usage.started + usage.succeeded
    finally:
        ledger.close()


def test_a_refused_glucose_report_charges_nothing(render_client: TestClient) -> None:
    """The report refuses without the choice and charges one unit once it renders."""
    refused = render_client.post(_REPORT, json=_readings(), params={"format": "json"})
    assert _refused_for_the_choice(refused)
    assert _export_units("test_user") == 0
    _grant("test_user")
    rendered = render_client.post(_REPORT, json=_readings(), params={"format": "json"})
    assert rendered.status_code == 200
    assert _export_units("test_user") == 1
