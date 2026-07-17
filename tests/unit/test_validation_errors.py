# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Validation-Error Handler Tests
"""The 422 handler serialises even when the echoed input is non-finite.

FastAPI's default handler echoes the offending value in the error detail;
``json.dumps(..., allow_nan=False)`` then crashed on a NaN/Infinity echo and
the 422 surfaced as a 500. These tests pin the sanitiser's branches directly
and the handler end-to-end on a minimal app with a bounded float field.
"""

from __future__ import annotations

import json
import math

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from fluctara.middleware.validation_errors import finite_safe, validation_error_response

NAN = float("nan")
INF = float("inf")


class Bounded(BaseModel):
    """Module-level so the route's stringified annotation resolves."""

    rr_ms: float = Field(..., ge=200.0, le=2500.0)


class TestFiniteSafe:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [(NAN, "nan"), (INF, "inf"), (float("-inf"), "-inf")],
    )
    def test_non_finite_floats_become_strings(self, value: float, expected: str) -> None:
        assert finite_safe(value) == expected

    def test_finite_float_and_scalars_pass_through(self) -> None:
        assert finite_safe(2.5) == 2.5
        assert finite_safe("x") == "x"
        assert finite_safe(7) == 7
        assert finite_safe(None) is None
        assert finite_safe(True) is True

    def test_containers_are_walked(self) -> None:
        value = {"a": [1.0, NAN, {"b": INF}], "c": (NAN, "keep")}
        assert finite_safe(value) == {"a": [1.0, "nan", {"b": "inf"}], "c": ["nan", "keep"]}


class TestHandlerEndToEnd:
    @pytest.fixture(scope="class")
    def client(self) -> TestClient:
        app = FastAPI()
        app.add_exception_handler(RequestValidationError, validation_error_response)

        @app.post("/echo")
        def echo(req: Bounded) -> dict[str, float]:
            return {"rr_ms": req.rr_ms}

        return TestClient(app, raise_server_exceptions=False)

    def test_nan_against_bounded_field_is_422_not_500(self, client: TestClient) -> None:
        response = client.post(
            "/echo",
            content=json.dumps({"rr_ms": NAN}, allow_nan=True).encode(),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail[0]["input"] == "nan"

    def test_infinity_echo_is_stringified(self, client: TestClient) -> None:
        response = client.post(
            "/echo",
            content=json.dumps({"rr_ms": INF}, allow_nan=True).encode(),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 422
        assert response.json()["detail"][0]["input"] == "inf"

    def test_ordinary_validation_error_shape_unchanged(self, client: TestClient) -> None:
        response = client.post("/echo", json={"rr_ms": 10.0})
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail[0]["type"] == "greater_than_equal"
        assert detail[0]["loc"] == ["body", "rr_ms"]
        assert detail[0]["input"] == 10.0

    def test_valid_request_untouched(self, client: TestClient) -> None:
        response = client.post("/echo", json={"rr_ms": 800.0})
        assert response.status_code == 200
        assert math.isclose(response.json()["rr_ms"], 800.0)
