# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS sample timing
"""Exercise EEG timing through conversion and delivered BrainVision recordings."""

from __future__ import annotations

import json
import struct
from datetime import datetime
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


def test_mixed_offsets_preserve_the_delivered_sample_clock(client: TestClient) -> None:
    """One UTC timeline must determine both BrainVision order and the sampling frequency."""
    account = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(account, get_auth_secret())}"
    rows = [
        {"participant_id": "p", "timestamp": "2026-03-29T03:00:00+02:00", "channels": {"Cz": 3}},
        {"participant_id": "p", "timestamp": "2026-03-29T00:59:59.500", "channels": {"Cz": 2}},
        {"participant_id": "p", "timestamp": "2026-03-29T00:59:59Z", "channels": {"Cz": 1}},
    ]
    try:
        reply = client.post(f"{BASE}/export", json={"format": "bids", "data": {"eeg": rows}})
        assert reply.status_code == 200
        with ZipFile(BytesIO(reply.content)) as archive:
            (signal,) = [name for name in archive.namelist() if name.endswith("_eeg.eeg")]
            assert struct.unpack("<3f", archive.read(signal)) == (1.0, 2.0, 3.0)
            assert json.loads(archive.read(signal[:-3] + "json"))["SamplingFrequency"] == 2
    finally:
        erase_user_data(account)


def test_naive_datetime_orders_runs_by_utc() -> None:
    """A local machine's time zone must not move a run across either neighbour."""
    rows = [
        {
            "participant_id": "p",
            "session_id": session,
            "sampling_rate": 2,
            "timestamp": when,
            "channels": {"Cz": sample},
        }
        for session, when, sample in [
            ("middle", datetime(2026, 7, 1, 12), 2),
            ("after", "2026-07-01T12:00:01+00:00", 3),
            ("before", "2026-07-01T11:59:59Z", 1),
        ]
    ]
    recordings, _ = bids_recordings_from_rows(rows, rows)
    assert [(r.run_label, r.samples_uv[0][0]) for r in recordings] == [
        ("01", 1),
        ("02", 2),
        ("03", 3),
    ]


@pytest.mark.parametrize("field", ["timestamp", "sampling_rate"])
def test_unrepresentable_input_releases_the_export(client: TestClient, field: str) -> None:
    """Reject integer overflow at the HTTP boundary before recording a delivery."""
    account = str(uuid4())
    client.headers["Authorization"] = f"Bearer {create_token(account, get_auth_secret())}"
    row = {"participant_id": "p", "sampling_rate": 128, "channels": {"Cz": 1}, field: 10**400}
    try:
        reply = client.post(f"{BASE}/export", json={"format": "bids", "data": {"eeg": [row]}})
        assert reply.status_code == 400
        assert "timing" in reply.json()["detail"]
        assert client.get(f"{BASE}/audit-log").json()["entries"] == []
    finally:
        erase_user_data(account)


@pytest.mark.parametrize(
    "times", [(-1e308, 1e308), (0.0, 5e-324), (0.0, 1e308), (0.0, 1e-14), (0.0, 1e304)]
)
def test_unrepresentable_interval_rate_or_duration_is_refused(times: tuple[float, float]) -> None:
    """Extreme finite endpoints must not create a zero rate or an infinite event time."""
    rows = [{"participant_id": "p", "timestamp": t, "channels": {"Cz": 1}} for t in times]
    with pytest.raises(BidsConversionError, match="timing"):
        bids_recordings_from_rows(rows, rows)
