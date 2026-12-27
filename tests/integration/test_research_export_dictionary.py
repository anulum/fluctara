# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research export dictionary ownership
"""Test downloaded copies and Python dictionary edits against a second account's archive."""

from __future__ import annotations

import csv
import json
from io import BytesIO, StringIO
from typing import Any
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.clinicalvalidation.research_export_compat import (
    DataDictionary,
    DataType,
    erase_user_data,
)
from fluctara.platform.auth import create_token, get_auth_secret
from tests.integration.test_research_export_selection import BASE, usage
from tests.integration.test_research_export_selection import owner as owner

pytestmark = pytest.mark.usefixtures("pro_members")


def _sessions(
    client: TestClient, selection: DataType, account: str
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Read the JSON and CSV definitions for sessions from an authenticated download."""
    response = client.post(
        f"{BASE}/export",
        headers={"Authorization": f"Bearer {create_token(account, get_auth_secret())}"},
        json={
            "format": "csv",
            "data_types": [selection.value],
            "data": {"sessions": [{"session_id": "research-session"}]},
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as archive:
        variables = json.loads(archive.read("data_dictionary.json"))["variables"]
        rows = csv.DictReader(StringIO(archive.read("data_dictionary.csv").decode()))
        return variables["sessions"], [r for r in rows if r["Data Type"] == "sessions"]


@pytest.mark.parametrize(
    ("source", "target"),
    [(DataType.SESSIONS, DataType.ALL), (DataType.ALL, DataType.SESSIONS)],
)
@pytest.mark.parametrize("in_process", [False, True], ids=["download", "python"])
def test_edits_stay_with_the_caller(
    client: TestClient, owner: str, source: DataType, target: DataType, in_process: bool
) -> None:
    """Editing either kind of result leaves the next account's two dictionaries intact."""
    other = str(uuid4())
    fields, rows = _sessions(client, source, owner)
    original = {name: details.copy() for name, details in fields.items()}
    assert original["session_id"]["description"] == "Session identifier"
    assert rows and any(r["Variable Name"] == "protocol_id" for r in rows)
    if in_process:
        fields = DataDictionary.generate([source])["variables"]["sessions"]
    try:
        fields["session_id"]["description"] = "local annotation"
        del fields["protocol_id"]
        fields["local"] = {"type": "string", "description": "local field"}
        current, current_rows = _sessions(client, target, other)
        assert current == original
        assert current_rows == rows
        assert DataDictionary.generate([target])["variables"]["sessions"] == original
        assert usage(owner) == usage(other) == (0, 0, 1)
    finally:
        # A regression must not contaminate the next account test.
        fields["session_id"]["description"] = original["session_id"]["description"]
        fields.clear()
        fields.update(original)
        erase_user_data(other)
