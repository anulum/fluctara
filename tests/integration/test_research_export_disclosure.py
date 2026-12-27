# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research archive disclosure
"""Check what leaves the account in a filtered research archive."""

from __future__ import annotations

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.clinicalvalidation.research_export_compat import (
    DeidentificationLevel,
    ExportConfig,
    ExportFormat,
    ResearchExportCompatibilityService,
)
from tests.integration.test_research_export_selection import BASE, usage
from tests.integration.test_research_export_selection import owner as owner

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.mark.parametrize("format_name", ["json", "csv", "excel"])
@pytest.mark.parametrize("level", ["pseudonymized", "full"])
def test_selection_stays_in_account_audit(
    client: TestClient, owner: str, format_name: str, level: str
) -> None:
    """Scan every archive member for selected, withdrawn and absent identifiers."""
    ids = ["study-member-kept", "study-member-withdrawn", "study-member-absent"]
    identity = {"participant_id": ids[1], "study_id": "trial"}
    grant = {**identity, "consent_version": "1", "consent_types": ["export"]}
    assert client.post(f"{BASE}/consent/record", json=grant).json()["success"]
    assert client.post(f"{BASE}/consent/withdraw", json=identity).json()["success"]
    payload = {
        "format": format_name,
        "deidentification_level": level,
        "participant_ids": ids,
        "data": {"sessions": [{"participant_id": value} for value in ids[:2]]},
    }
    response = client.post(f"{BASE}/export", json=payload)
    assert response.status_code == 200
    assert response.headers["x-fluctara-export-records"] == "1"
    assert response.headers["x-fluctara-export-withheld"] == "1"
    with ZipFile(BytesIO(response.content)) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    for content in members.values():
        for identifier in ids:
            assert identifier.encode() not in content
    metadata = "data.json" if format_name == "json" else "export_metadata.json"
    config = json.loads(members[metadata])["config"]
    assert config["participant_filter_applied"] is True
    assert "participant_ids" not in config
    assert b"SUB_" in members.get("sessions.csv", members[metadata])
    entry = client.get(f"{BASE}/audit-log").json()["entries"][-1]
    assert entry["participant_ids"] == ids
    assert entry["details"]["withheld_participants"] == [ids[1]]
    assert usage(owner) == (0, 0, 1)


def test_filter_respects_every_named_participant() -> None:
    """Keep only rows with at least one ID and no ID outside the selection."""
    service = ResearchExportCompatibilityService()
    selected = ["chosen", "7"]
    options = ExportConfig(
        format=ExportFormat.JSON,
        participant_ids=selected,
        deidentification_level=DeidentificationLevel.NONE,
    )
    keep: list[dict[str, str | int]] = [
        {"Subject_ID": " chosen "},
        {"User_ID": 7},
        {"participant_id": "chosen", "subject_id": "7"},
    ]
    outside: list[dict[str, str | int]] = [
        {"participant_id": "chosen", "USER_ID": "outside"},
        {"user_id": "chosen", "subject_id": "outside"},
        {"age": 28},
    ]
    result = service.export_data(options, {"sessions": keep + outside})
    with ZipFile(BytesIO(result["archive"])) as archive:
        assert json.loads(archive.read("data.json"))["data"]["sessions"] == keep
    assert result["withheld_records"] == 0
    assert "participant_ids" not in result["config"]
    assert service.get_audit_log()[-1]["participant_ids"] == selected
    assert options.to_dict()["participant_ids"] == selected


@pytest.mark.parametrize("invalid", [[" "], ["valid", ""]])
def test_blank_filter_does_not_charge(client: TestClient, owner: str, invalid: list[str]) -> None:
    """Refuse blank participant choices without settling an export unit."""
    payload = {"participant_ids": invalid, "data": {"sessions": [{"user_id": "valid"}]}}
    assert client.post(f"{BASE}/export", json=payload).status_code == 400
    assert usage(owner) == (0, 0, 0)
    assert client.get(f"{BASE}/audit-log").json()["entries"] == []


def test_numeric_zero_is_pseudonymized_without_a_filter() -> None:
    """Use the same pseudonym for zero represented as an integer or as text."""
    service = ResearchExportCompatibilityService()
    options = ExportConfig(format=ExportFormat.JSON)
    result = service.export_data(
        options, {"sessions": [{"participant_id": 0}, {"subject_id": "0"}]}
    )
    with ZipFile(BytesIO(result["archive"])) as archive:
        document = json.loads(archive.read("data.json"))
    first, second = document["data"]["sessions"]
    assert first["participant_id"] == second["subject_id"]
    assert second["subject_id"].startswith("SUB_")
    assert document["config"]["participant_filter_applied"] is False
