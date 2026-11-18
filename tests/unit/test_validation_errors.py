# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Validation-Error Handler Tests
"""The 422 handler serialises even when the echoed input cannot be encoded.

FastAPI's default handler echoes the offending value in the error detail;
``json.dumps(..., allow_nan=False)`` then crashed on a NaN/Infinity echo, and
UTF-8 encoding crashed on a lone surrogate echo, so the 422 surfaced as a 500.
These tests pin the sanitiser's branches directly and the handler end-to-end on
a minimal app with a bounded float field and a bounded string field.
"""

from __future__ import annotations

import json
import math

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from fluctara.middleware.validation_errors import json_safe, validation_error_response

NAN = float("nan")
INF = float("inf")
LONE = chr(0xD800)
REPLACEMENT = chr(0xFFFD)
JSON_LONE_ESCAPE = chr(92) + "ud800"


class Bounded(BaseModel):
    """Module-level so the route's stringified annotation resolves."""

    rr_ms: float = Field(..., ge=200.0, le=2500.0)


class Named(BaseModel):
    """Module-level so the route's stringified annotation resolves."""

    name: str = Field(..., max_length=8)


class TestJsonSafe:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [(NAN, "nan"), (INF, "inf"), (float("-inf"), "-inf")],
    )
    def test_non_finite_floats_become_strings(self, value: float, expected: str) -> None:
        assert json_safe(value) == expected

    def test_finite_float_and_scalars_pass_through(self) -> None:
        assert json_safe(2.5) == 2.5
        assert json_safe("x") == "x"
        assert json_safe(7) == 7
        assert json_safe(None) is None
        assert json_safe(True) is True

    def test_containers_are_walked(self) -> None:
        value = {"a": [1.0, NAN, {"b": INF}], "c": (NAN, "keep")}
        assert json_safe(value) == {"a": [1.0, "nan", {"b": "inf"}], "c": ["nan", "keep"]}

    def test_lone_surrogates_in_strings_and_keys_become_replacement_characters(self) -> None:
        value = {f"key{LONE}": [f"a{LONE}b", (chr(0xDFFF),)], "plain": "caf\u00e9"}
        assert json_safe(value) == {
            f"key{REPLACEMENT}": [f"a{REPLACEMENT}b", [REPLACEMENT]],
            "plain": "caf\u00e9",
        }
        json.dumps(json_safe(value), ensure_ascii=False).encode("utf-8")

    def test_characters_outside_the_basic_plane_are_kept(self) -> None:
        emoji = chr(0x1F600)
        assert json_safe(f"ok {emoji}") == f"ok {emoji}"


class TestHandlerEndToEnd:
    @pytest.fixture(scope="class")
    def client(self) -> TestClient:
        app = FastAPI()
        app.add_exception_handler(RequestValidationError, validation_error_response)

        @app.post("/echo")
        def echo(req: Bounded) -> dict[str, float]:
            return {"rr_ms": req.rr_ms}

        @app.post("/named")
        def named(req: Named) -> dict[str, str]:
            return {"name": req.name}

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

    def test_lone_surrogate_echo_is_422_not_500(self, client: TestClient) -> None:
        body = '{"name": "ab' + JSON_LONE_ESCAPE + '"}'
        response = client.post(
            "/named",
            content=body.encode("ascii"),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 422
        response.content.decode("utf-8")
        detail = response.json()["detail"]
        assert detail[0]["loc"] == ["body", "name"]
        assert detail[0]["input"] == f"ab{REPLACEMENT}"

    def test_lone_surrogate_in_an_echoed_key_is_422_not_500(self, client: TestClient) -> None:
        lone_key = '{"x' + JSON_LONE_ESCAPE + '": 1}'
        missing = client.post(
            "/named",
            content=lone_key.encode("ascii"),
            headers={"content-type": "application/json"},
        )
        assert missing.status_code == 422
        assert missing.json()["detail"][0]["input"] == {f"x{REPLACEMENT}": 1}
