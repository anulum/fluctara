# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research archive selection and accounting
"""Verify filtering, withdrawal and export charges through authenticated HTTP."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.export_accounting import EXPORT_RESOURCE
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.clinicalvalidation.research_export_compat import erase_user_data
from fluctara.config import billing_db_path
from fluctara.platform.auth import create_token, get_auth_secret

pytestmark = pytest.mark.usefixtures("pro_members")

BASE = "/api/v2/research-export"
DATA = {"sessions": [{"participant_id": name} for name in ("included", "withdrawn", "outside")]}


@pytest.fixture
def owner(client: TestClient, tmp_path: Path) -> Iterator[str]:
    """Use a separate account for each consent store, audit trail and allowance."""
    identifier = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(identifier, get_auth_secret())}"
    key = "FLUCTARA_BILLING_DB_PATH"
    previous = os.environ.get(key)
    os.environ[key] = str(tmp_path / "billing.db")
    try:
        yield identifier
    finally:
        if previous is None:
            del os.environ[key]
        else:
            os.environ[key] = previous
        erase_user_data(identifier)


def usage(owner: str) -> tuple[int, int, int]:
    """Read reservations, work in progress and settled units from the durable ledger."""
    ledger = ResourceLedger(billing_db_path())
    try:
        units = ledger.usage(owner, EXPORT_RESOURCE, now=int(time.time()))
        return units.reserved, units.started, units.succeeded
    finally:
        ledger.close()


@pytest.mark.parametrize(
    "options",
    [
        {"participant_ids": []},
        {"request": {"participant_ids": []}},
        {"request": {"format": "json"}, "participant_ids": ["included"]},
        {"request": {"data": DATA}},
    ],
)
def test_ambiguous_selection_cannot_deliver_or_charge(
    client: TestClient, owner: str, options: dict[str, object]
) -> None:
    """An empty filter or a split request must never silently export every record."""
    response = client.post(f"{BASE}/export", json={**options, "data": DATA})
    assert response.status_code == 400
    assert response.json()["detail"].startswith("Invalid parameter:")
    assert "outside" not in response.text
    assert client.get(f"{BASE}/audit-log").json()["entries"] == []
    assert usage(owner) == (0, 0, 0)


@pytest.mark.parametrize("wrapped", [False, True])
def test_participant_selection_precedes_withdrawal(
    client: TestClient, owner: str, wrapped: bool
) -> None:
    """Inspect ZIP bytes, withheld counts and one successful delivery in either shape."""
    study = {"study_id": "study"}
    identity = {**study, "participant_id": "withdrawn"}
    assert client.post(f"{BASE}/consent/withdraw", json=identity).status_code == 404
    grant = {**identity, "consent_version": "1", "consent_types": ["export"]}
    assert client.post(f"{BASE}/consent/record", json=grant).json()["success"]
    assert client.get(f"{BASE}/consent/participants", params=study).json()["participants"] == [
        "withdrawn"
    ]
    assert client.post(f"{BASE}/consent/withdraw", json=identity).json()["success"]
    assert client.get(f"{BASE}/consent/check", params=identity).json()["has_valid_consent"] is False
    options = {
        **study,
        "format": "json",
        "deidentification_level": "none",
        "participant_ids": ["included", "withdrawn"],
    }
    body = {"request": options} if wrapped else options
    response = client.post(f"{BASE}/export", json={**body, "data": DATA})
    assert response.status_code == 200
    assert response.headers["x-fluctara-export-records"] == "1"
    assert response.headers["x-fluctara-export-withheld"] == "1"
    with ZipFile(BytesIO(response.content)) as archive:
        rows = json.loads(archive.read("data.json"))["data"]["sessions"]
    assert rows == [{"participant_id": "included"}]
    entry = client.get(f"{BASE}/audit-log").json()["entries"][-1]
    assert entry["details"]["withheld_participants"] == ["withdrawn"]
    assert usage(owner) == (0, 0, 1)


def test_reference_and_invalid_requests_are_free(client: TestClient, owner: str) -> None:
    """Discover the catalogue and verify that all refusal layers release their units."""
    assert "json" in {item["id"] for item in client.get(f"{BASE}/formats").json()["formats"]}
    types = client.get(f"{BASE}/data-types").json()["data_types"]
    assert "sessions" in {item["id"] for item in types}
    levels = client.get(f"{BASE}/deidentification-levels").json()["levels"]
    assert "pseudonymized" in {item["id"] for item in levels}
    for payload, field in (
        ({"request": 42}, "request"),
        ({"format": 42}, "format"),
        ({"format": "unsupported"}, "format"),
        ({"data": {"unsupported": []}}, "data keys"),
    ):
        response = client.post(f"{BASE}/export", json=payload)
        assert response.status_code == 400
        assert response.json()["detail"].startswith(f"Invalid parameter: {field}")
    assert usage(owner) == (0, 0, 0)
