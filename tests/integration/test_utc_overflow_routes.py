# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unrepresentable Timestamp Route Refusals
"""Every route whose body carries a caller timestamp refuses one without a UTC form.

``datetime.astimezone`` raises ``OverflowError`` for an instant outside the UTC range
of ``datetime``, and Pydantic does not turn that into a field error, so these nine
routes answered such a timestamp with a 500. The real app must now answer 422 and
name the field, accept an ordinary offset timestamp in the same place, and record
nothing for the refused request.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.utc_instants import OUT_OF_RANGE_MESSAGE

USER = "utc-range-operator"
UNREPRESENTABLE_UTC = ("9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00+01:00")
ORDINARY_OFFSET = "2026-11-18T08:00:00+01:00"

#: (method, URL, body path to the timestamp's object, timestamp field)
CASES: tuple[tuple[str, str, tuple[str | int, ...], str], ...] = (
    ("POST", "/api/v1/context-profile/events", ("fields", 0), "observed_at"),
    ("POST", "/api/v1/context-profile/events", ("fields", 0), "expires_at"),
    ("POST", "/api/v1/protocol-packages/compile", (), "compile_at"),
    ("POST", "/api/v1/capabilities/visual-calibrations", (), "measured_at"),
    ("POST", "/api/v1/capabilities/visual-calibrations", (), "expires_at"),
    ("POST", "/api/v1/cosmic/sonification/compile", (), "compiled_at"),
    (
        "POST",
        "/api/v1/cosmic/lab/explorations",
        ("content", "sonification_request"),
        "compiled_at",
    ),
    (
        "PUT",
        "/api/v1/cosmic/lab/explorations/exploration-1",
        ("content", "sonification_request"),
        "compiled_at",
    ),
    ("POST", "/api/v1/personalization/constraint-compile", (), "compile_at"),
    ("POST", "/api/v1/personalization/constraint-compile/registered", (), "compile_at"),
    ("POST", "/api/v1/session-history", ("command",), "compile_at"),
    ("POST", "/api/v1/body-profile/revisions", ("fields", 0), "effective_at"),
    ("POST", "/api/v1/body-profile/revisions", ("fields", 0), "expires_at"),
)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Create one real app whose stores all live under ``tmp_path``."""

    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", USER)
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(USER, _AUTH_SECRET)}"
    yield client


def _body(path: tuple[str | int, ...], field: str, value: str) -> Any:
    """Nest ``{field: value}`` along ``path``; an integer step is a list item."""

    if not path:
        return {field: value}
    inner = _body(path[1:], field, value)
    return [inner] if isinstance(path[0], int) else {path[0]: inner}


def _field_errors(response: Any, loc: list[str | int]) -> list[dict[str, Any]]:
    assert response.status_code == 422, response.text
    response.content.decode("utf-8")
    detail = response.json()["detail"]
    return [item for item in detail if item["loc"] == loc]


@pytest.mark.parametrize("instant", UNREPRESENTABLE_UTC)
@pytest.mark.parametrize(("method", "url", "path", "field"), CASES)
def test_unrepresentable_timestamps_are_field_refusals(
    client: TestClient,
    method: str,
    url: str,
    path: tuple[str | int, ...],
    field: str,
    instant: str,
) -> None:
    """The route answers 422 naming the timestamp, without exception text."""

    response = client.request(method, url, json=_body(path, field, instant))
    errors = _field_errors(response, ["body", *path, field])
    assert len(errors) == 1
    assert OUT_OF_RANGE_MESSAGE in errors[0]["msg"]
    assert "Overflow" not in response.text
    assert "out of range" not in response.text


@pytest.mark.parametrize(("method", "url", "path", "field"), CASES)
def test_an_ordinary_offset_timestamp_is_accepted_in_the_same_place(
    client: TestClient,
    method: str,
    url: str,
    path: tuple[str | int, ...],
    field: str,
) -> None:
    """The same field with an ordinary offset raises no error of its own."""

    response = client.request(method, url, json=_body(path, field, ORDINARY_OFFSET))
    assert _field_errors(response, ["body", *path, field]) == []


def test_refused_timestamps_record_nothing(client: TestClient) -> None:
    """Lab explorations and visual calibrations stay empty after refused writes."""

    for method, url, path, field in CASES:
        client.request(method, url, json=_body(path, field, UNREPRESENTABLE_UTC[0]))
    explorations = client.get("/api/v1/cosmic/lab/explorations")
    assert explorations.status_code == 200, explorations.text
    assert explorations.json()["items"] == []
    calibrations = client.get("/api/v1/capabilities/visual-calibrations")
    assert calibrations.status_code == 200, calibrations.text
    assert calibrations.json() == []
