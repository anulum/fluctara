# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy Catalogue By-Id Read Coverage
"""Authenticated by-id success reads on the therapy catalogue routes.

The exercise catalogue is static. Progress requires an explicit choice and
only returns the authenticated subject's results.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def test_get_exercise_by_valid_id(app_client: TestClient) -> None:
    listing = app_client.get("/api/v1/therapy/exercises", headers=_auth("alice"))
    assert listing.status_code == 200
    exercise_id = listing.json()["exercises"][0]["id"]

    fetched = app_client.get(f"/api/v1/therapy/exercises/{exercise_id}", headers=_auth("alice"))
    assert fetched.status_code == 200
    assert fetched.json()["id"] == exercise_id


def test_get_progress_for_valid_measure(
    app_client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Exercise the authenticated report path with an explicit biometric choice."""
    grant_biometrics("alice")
    measures = app_client.get("/api/v1/therapy/assessments", headers=_auth("alice"))
    assert measures.status_code == 200
    measure_id = measures.json()["measures"][0]["id"]

    progress = app_client.get(
        f"/api/v1/therapy/assessments/{measure_id}/progress", headers=_auth("alice")
    )
    assert progress.status_code == 200
