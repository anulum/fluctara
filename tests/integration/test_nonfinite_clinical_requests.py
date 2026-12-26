# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Non-Finite Clinical/Session Request Numerics Are 422
"""Non-finite client floats into session/clinical/control request bodies are 422.

The session-recording, effectiveness-baseline, clinical-discovery, SCIP patient
and SSGF-control request models carry client floats that are stored as session
telemetry or fed into clinical/control maths. A plain Pydantic float accepts
JSON ``NaN``/``Infinity`` by default and a single-sided bound still admits one
infinity, so each model now carries ``model_config = ConfigDict(allow_inf_nan=
False)`` — a non-finite value (scalar or ``list[float]`` element) is a ``422``
before it is stored or computed on. Even when the minimal payload omits other
required fields, a ``finite_number`` validation error is present.
"""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

NAN = float("nan")
INF = float("inf")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('clinical_user', _AUTH_SECRET)}"
    return c


def _request(client: TestClient, method: str, path: str, payload: dict[str, object]) -> Response:
    value: Response = client.request(
        method.upper(),
        path,
        content=json.dumps(payload, allow_nan=True).encode(),
        headers={"content-type": "application/json"},
    )
    return value


def _assert_finite_422(resp: Response) -> None:
    assert resp.status_code == 422
    assert any(err["type"] == "finite_number" for err in resp.json()["detail"])


# (method, path, non-finite payload) — one per changed request model.
CASES = [
    # sessions — stored telemetry
    ("patch", "/api/v1/sessions/nope", {"evs_avg": NAN}),  # UpdateSessionRequest
    ("post", "/api/v1/sessions/nope/recording", {"samples": [{"t_s": NAN}]}),  # RecordingSample
    # effectiveness baseline
    ("post", "/api/v2/effectiveness/baseline", {"heart_rate_avg": NAN}),  # BaselineRequest
    # clinical discovery maths
    ("post", "/api/v1/discovery/readiness", {"prior_sleep_quality": INF}),  # ReadinessRequest
    ("post", "/api/v1/discovery/dose", {"evs_score": NAN, "duration_min": 10.0}),  # DoseRequest
    ("post", "/api/v1/discovery/reproducibility", {"evs_scores": [1.0, NAN]}),  # Reproducibility
    ("post", "/api/v1/discovery/polyvagal", {"rmssd_ms": NAN}),  # PolyvagalRequest
    (
        "post",
        "/api/v1/discovery/washout/u1/baseline",
        {"measured_effect": NAN, "hours_since_session": 1.0},
    ),
    # SCIP clinical patient records
    ("post", "/api/v3/scip/patients", {"height_cm": NAN}),  # PatientCreateRequest
    ("put", "/api/v3/scip/patients/p1", {"weight_kg": INF}),  # PatientUpdateRequest
    ("post", "/api/v3/scip/sessions/s1/record", {"pre_session_r_global": NAN}),  # SessionRecord
    ("post", "/api/v3/scip/outcomes/record", {"total_score": NAN}),  # OutcomeRecordRequest
    ("post", "/api/v3/scip/jobs/submit", {"timeout_seconds": INF}),  # JobSubmitRequest
    # SSGF control
    ("post", "/api/v3/ssgf/init", {"lr_z": NAN}),  # SSGFInitRequest
]


class TestNonFiniteClinicalRequestsAre422:
    @pytest.mark.parametrize(("method", "path", "payload"), CASES)
    def test_non_finite_is_422(
        self, client: TestClient, method: str, path: str, payload: dict[str, object]
    ) -> None:
        _assert_finite_422(_request(client, method, path, payload))

    def test_finite_discovery_dose_succeeds(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("clinical_user")
        resp = client.post("/api/v1/discovery/dose", json={"evs_score": 60.0, "duration_min": 20.0})
        assert resp.status_code == 200

    def test_finite_ssgf_init_succeeds(self, client: TestClient) -> None:
        resp = client.post("/api/v3/ssgf/init", json={"lr_z": 0.01, "sigma_g": 0.1})
        assert resp.status_code in (200, 201)
