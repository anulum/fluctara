# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Non-Finite Request Sweep (final closure) Is 422
"""Representative closure of the non-finite request-model sweep.

The final batch gave ``model_config = ConfigDict(allow_inf_nan=False)`` to every
remaining request model across the API surface whose float fields were neither
already bounded nor a server-output ``*Response``. Every such client float —
theta-gamma IAF, EVS sample voltage, sleep-stage duration, research t-test
sample, temporal ingest value, spatial-scene frequency, predictive metric,
gamification/community goal — is now a ``422`` on a non-finite value instead of
flowing into the computation or store. This suite drives a representative route
per subsystem to pin the wiring across the batch (the config itself is uniform
and exercised at import by every module's existing tests).
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

NAN = float("nan")
INF = float("inf")


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return a client signed in as the sweep account."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('sweep_user', _AUTH_SECRET)}"
    return c


def _post(client: TestClient, path: str, payload: dict[str, object]) -> Response:
    value: Response = client.post(
        path,
        content=json.dumps(payload, allow_nan=True).encode(),
        headers={"content-type": "application/json"},
    )
    return value


def _assert_finite_422(resp: Response) -> None:
    assert resp.status_code == 422
    assert any(err["type"] == "finite_number" for err in resp.json()["detail"])


# One representative route per subsystem touched by the final batch.
CASES = [
    ("/api/v1/theta-gamma/personalize", {"target": "focus", "iaf_hz": NAN}),
    ("/api/v1/evs/sample", {"voltage": INF}),
    ("/api/v1/sleep/sessions/s1/stage", {"stage": "n2", "duration_min": NAN}),
    ("/api/v3/research-core/analysis/ttest", {"pre_data": [1.0, NAN], "post_data": [2.0, 3.0]}),
    ("/api/v1/temporal/ingest", {"channel": "load", "value": INF}),
    ("/api/v3/spatial/scene/create", {"scene_type": "dome", "frequency": NAN, "intensity": 0.5}),
    ("/api/v1/predictive/metrics", {"metric_type": "hrv_rmssd", "value": NAN, "source": "watch"}),
    ("/api/v1/gamification/challenges/c1/progress", {"amount": INF}),
]


class TestNonFiniteRequestSweepAre422:
    """One representative request model per subsystem refuses non-finite numbers."""

    @pytest.mark.parametrize(("path", "payload"), CASES)
    def test_non_finite_is_422(
        self, client: TestClient, path: str, payload: dict[str, object]
    ) -> None:
        """A NaN or infinite number in the request is a 422 finite-number error."""
        _assert_finite_422(_post(client, path, payload))

    def test_finite_temporal_ingest_succeeds(self, client: TestClient) -> None:
        """A finite temporal value is accepted."""
        resp = client.post("/api/v1/temporal/ingest", json={"channel": "load", "value": 42.0})
        assert resp.status_code in (200, 201)
