# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS recording identity
"""Verify EEG identity from the source row to the delivered BrainVision samples."""

from __future__ import annotations

import struct
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from fluctara.clinicalvalidation.research_export_bids import (
    BidsConversionError,
    bids_recordings_from_rows,
)
from fluctara.clinicalvalidation.research_export_compat import erase_user_data
from fluctara.platform.auth import create_token, get_auth_secret

pytestmark = pytest.mark.usefixtures("pro_members")

BASE = "/api/v2/research-export"


@pytest.mark.parametrize("field", ["user_id", "SUBJECT_ID", "Participant_Id"])
def test_conflicting_participants_never_produce_an_archive(client: TestClient, field: str) -> None:
    """Return a generic refusal without recording a successful export or exposing IDs."""
    account = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(account, get_auth_secret())}"
    row = {
        "participant_id": "first-private",
        field: "second-private",
        "channels": {"Cz": 1.0},
        "sampling_rate": 128,
    }
    try:
        response = client.post(f"{BASE}/export", json={"format": "bids", "data": {"eeg": [row]}})
        assert response.status_code == 400
        assert "conflicting participant" in response.json()["detail"]
        assert "first-private" not in response.text
        assert "second-private" not in response.text
        assert client.get(f"{BASE}/audit-log").json()["entries"] == []
    finally:
        erase_user_data(account)


def test_zero_session_and_unlabelled_session_deliver_separate_samples(client: TestClient) -> None:
    """Read back each run in chronological order, including an explicit zero session."""
    account = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(account, get_auth_secret())}"
    common = {"participant_id": "p", "sampling_rate": 1}
    rows = [
        {**common, "timestamp": 2, "channels": {"Cz": 9.0}},
        {**common, "timestamp": 1, "session_id": 0, "channels": {"Cz": 2.0}},
    ]
    try:
        response = client.post(f"{BASE}/export", json={"format": "bids", "data": {"eeg": rows}})
        assert response.status_code == 200
        with ZipFile(BytesIO(response.content)) as archive:
            signals = sorted(name for name in archive.namelist() if name.endswith("_eeg.eeg"))
            assert len(signals) == 2
            assert "_run-01_" in signals[0] and "_run-02_" in signals[1]
            assert [struct.unpack("<f", archive.read(name))[0] for name in signals] == [2.0, 9.0]
    finally:
        erase_user_data(account)


def test_matching_aliases_share_one_recording() -> None:
    """Match mixed case, spaces and numeric zero without using the displayed pseudonym."""
    source: list[dict[str, str | int | None]] = [
        {"Subject_Id": 0, "USER_ID": " 0 ", "timestamp": 1},
        {"participant_id": "0", "subject_id": None, "timestamp": 2},
    ]
    shown = [{"participant_id": "SUB_x", "channels": {"Cz": value}} for value in [1.0, 2.0]]
    (recording,), _ = bids_recordings_from_rows(source, shown)
    assert recording.participant_id == "0"
    assert recording.samples_uv == ((1.0,), (2.0,))


@pytest.mark.parametrize("field", ["participant_id", "session_id"])
@pytest.mark.parametrize("invalid", [False, ["nested"], {"id": "value"}, float("inf")])
def test_invalid_identity_is_not_stringified(field: str, invalid: object) -> None:
    """Prevent malformed IDs from colliding with literal strings in another record."""
    rows = [{"participant_id": "p", "channels": {"Cz": 2.0}, "sampling_rate": 128, field: invalid}]
    with pytest.raises(BidsConversionError, match="identifier"):
        bids_recordings_from_rows(rows, rows)
