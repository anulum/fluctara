# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The HRV-based ANS selector needs the biometric choice
"""``POST /api/v1/protocols/ans/select`` reads the caller's RMSSD, SDNN and LF/HF powers.

It keeps nothing, but the values are biometric, so the selection needs ``PUR-BIOMETRIC``.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_SELECT = "/api/v1/protocols/ans/select"
_METRICS = {"rmssd_ms": 40.0, "sdnn_ms": 50.0, "lf_power": 0.4, "hf_power": 0.3}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh rights store and a private database per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _as(user_id: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return client


def test_selection_needs_the_choice_and_works_with_it() -> None:
    """Without the choice the selection answers 403; with it a protocol is selected."""
    refused = _as("ans-select-consent").post(_SELECT, json=_METRICS)
    assert refused.status_code == 403
    detail = refused.json()["detail"]
    assert (detail["purpose"], detail["reason"]) == ("PUR-BIOMETRIC", "missing_grant")

    get_rights_store().record_grant(
        "ans-select-granted",
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    selected = _as("ans-select-granted").post(_SELECT, json=_METRICS)
    assert selected.status_code == 200
    assert "mode" in selected.json()
