# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research consent isolation
"""Check the consent boundary shared by HTTP and Python research exports."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.clinicalvalidation.research_export_compat import (
    DataType,
    DeidentificationLevel,
    ExportConfig,
    ExportFormat,
    ResearchExportCompatibilityService,
    ResearchExportRefusal,
    erase_user_data,
    get_research_export_compat_service,
)
from fluctara.platform.auth import create_token, get_auth_secret

BASE = "/api/v2/research-export/consent"
FIRST = {"participant_id": "group:one", "study_id": "trial"}
SECOND = {"participant_id": "group", "study_id": "one:trial"}


def test_empty_selection_cannot_export_all_rows(tmp_path: Path) -> None:
    """Refuse the explicit empty list before writing an export audit entry."""
    destination = tmp_path / "archives"
    service = ResearchExportCompatibilityService(base_dir=destination)
    with pytest.raises(ResearchExportRefusal, match="participant_ids"):
        service.export_data(ExportConfig(participant_ids=[]), {"sessions": [FIRST, SECOND]})
    assert service.get_audit_log() == []
    assert not destination.exists()


def test_grant_does_not_authorize_or_withdraw_a_different_pair(client: TestClient) -> None:
    """A colon in either identifier must leave the other grant untouched."""
    owner = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    try:
        grant = {**FIRST, "consent_version": "1", "consent_types": ["export"]}
        assert client.post(f"{BASE}/record", json=grant).json()["success"]
        assert client.get(f"{BASE}/check", params=SECOND).json()["has_valid_consent"] is False
        assert client.post(f"{BASE}/withdraw", json=SECOND).status_code == 404
        assert client.get(f"{BASE}/check", params=FIRST).json()["has_valid_consent"] is True
        assert len(get_research_export_compat_service(owner).get_audit_log()) == 1
    finally:
        erase_user_data(owner)


def test_other_grant_cannot_restore_withdrawn_rows(client: TestClient) -> None:
    """Read the archive and audit after granting a second pair through HTTP."""
    owner = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(owner, get_auth_secret())}"
    try:
        grant = {"consent_version": "1", "consent_types": ["export"]}
        assert client.post(f"{BASE}/record", json={**FIRST, **grant}).json()["success"]
        assert client.post(f"{BASE}/withdraw", json=FIRST).json()["success"]
        assert client.post(f"{BASE}/record", json={**SECOND, **grant}).json()["success"]
        service = get_research_export_compat_service(owner)
        config = ExportConfig(
            format=ExportFormat.JSON,
            deidentification_level=DeidentificationLevel.NONE,
            data_types=[DataType.EEG, DataType.SESSIONS, DataType.EEG],
        )
        result = service.export_data(config, {"sessions": [FIRST, SECOND]}, user_id=owner)
        with ZipFile(BytesIO(result["archive"])) as archive:
            assert json.loads(archive.read("data.json"))["data"]["sessions"] == [SECOND]
            dictionary = json.loads(archive.read("data_dictionary.json"))
            assert list(dictionary["variables"]) == ["eeg", "sessions"]
        assert result["withheld_records"] == 1
        assert service.get_audit_log()[-1]["details"]["withheld_participants"] == ["group:one"]
        assert client.get(f"{BASE}/check", params=FIRST).json()["has_valid_consent"] is False
        assert client.get(f"{BASE}/check", params=SECOND).json()["has_valid_consent"] is True
    finally:
        erase_user_data(owner)
