# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Numbers in downloadable research records
"""Verify the archive and the account when a record has a non-finite number."""

from __future__ import annotations

import csv
import json
import math
from io import BytesIO, StringIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from tests.integration.test_research_export_selection import BASE, usage
from tests.integration.test_research_export_selection import owner as owner

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.mark.parametrize("file_format", ["json", "csv", "excel"])
@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999", "-1e999"])
def test_an_unrepresentable_reading_costs_no_export(
    client: TestClient, owner: str, file_format: str, number: str
) -> None:
    """A bad nested reading must leave neither a delivered archive nor a ledger entry."""
    body = (
        '{"format":"' + file_format + '",'
        '"data":{"sessions":[{"items":[{"reading":' + number + "}]}]}}"
    )
    reply = client.post(
        f"{BASE}/export", content=body, headers={"Content-Type": "application/json"}
    )
    assert reply.status_code == 400
    assert reply.json() == {
        "detail": "Invalid parameter: Export records must contain only finite numbers"
    }
    assert client.get(f"{BASE}/audit-log").json()["entries"] == []
    assert usage(owner) == (0, 0, 0)


def test_a_scalar_csv_reading_is_also_checked(client: TestClient, owner: str) -> None:
    """The plain cell must obey the same condition as a cell that holds a JSON array."""
    reply = client.post(
        f"{BASE}/export",
        content='{"format":"csv","data":{"sessions":[{"value":1e999}]}}',
        headers={"Content-Type": "application/json"},
    )
    assert reply.status_code == 400
    assert usage(owner) == (0, 0, 0)


@pytest.mark.parametrize("file_format", ["json", "csv"])
def test_only_included_records_count_and_text_stays_text(
    client: TestClient, owner: str, file_format: str
) -> None:
    """Select one record, excluding an unusable one, and inspect the actual ZIP."""
    body = (
        '{"request":{"format":"' + file_format + '","participant_ids":["chosen"]},'
        '"data":{"sessions":[{"participant_id":"other","reading":1e999},'
        '{"participant_id":"chosen","items":[{"reading":-0.0,"label":"NaN"},'
        '{"reading":1.25,"label":"Infinity"}]}]}}'
    )
    reply = client.post(
        f"{BASE}/export", content=body, headers={"Content-Type": "application/json"}
    )
    assert reply.status_code == 200
    with ZipFile(BytesIO(reply.content)) as archive:
        if file_format == "json":
            (row,) = json.loads(archive.read("data.json"))["data"]["sessions"]
            items = row["items"]
        else:
            (record,) = csv.DictReader(StringIO(archive.read("sessions.csv").decode()))
            items = json.loads(record["items"])
    assert items == [{"reading": -0.0, "label": "NaN"}, {"reading": 1.25, "label": "Infinity"}]
    assert math.copysign(1.0, items[0]["reading"]) == -1.0
    assert len(client.get(f"{BASE}/audit-log").json()["entries"]) == 1
    assert usage(owner) == (0, 0, 1)
