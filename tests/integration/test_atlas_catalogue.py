# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body atlas catalogue links
"""Exercise the atlas and its legacy alias through authenticated catalogue discovery."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

_PREFIXES = ("/api/v1/atlas", "/api/v1/body-atlas")


@pytest.mark.parametrize("prefix", _PREFIXES)
def test_meridian_links(client: TestClient, prefix: str) -> None:
    """Follow every published ID into details, the clock and the acupoint subset."""
    records = client.get(f"{prefix}/meridians").json()["meridians"]
    points = client.get(f"{prefix}/acupoints").json()["acupoints"]
    assert len(records) == 12
    assert {p["meridian"] for p in points} == {r["abbreviation"] for r in records} | {"CV", "GV"}
    for extra in ("CV", "GV"):
        assert client.get(f"{prefix}/acupoints", params={"meridian": extra}).json()[
            "acupoints"
        ] == [p for p in points if p["meridian"] == extra]
    for record in records:
        key = record["id"]
        code = record["abbreviation"]
        assert client.get(f"{prefix}/meridians/{key}").json() == record
        expected = {"acupoints": [p for p in points if p["meridian"] == code]}
        for selector in (code.lower(), key, key.upper()):
            assert (
                client.get(f"{prefix}/acupoints", params={"meridian": selector}).json() == expected
            )
        for hour in (record["peak_hour_start"], record["peak_hour_end"] - 1):
            assert client.get(f"{prefix}/active-meridian", params={"hour": hour}).json() == record


@pytest.mark.parametrize("prefix", _PREFIXES)
def test_clock_and_unknown_filters(client: TestClient, prefix: str) -> None:
    """Retain cyclic hours, the noon default and empty results for unknown codes."""
    assert client.get(f"{prefix}/active-meridian").json()["id"] == "heart"
    for hour in (-1, 0, 23, 24):
        assert (
            client.get(f"{prefix}/active-meridian", params={"hour": hour}).json()["id"]
            == "gallbladder"
        )
    assert client.get(f"{prefix}/acupoints?meridian=unknown").json() == {"acupoints": []}
    assert client.get(f"{prefix}/active-meridian?hour=half").status_code == 422


@pytest.mark.parametrize("prefix", _PREFIXES)
def test_layer_links(client: TestClient, prefix: str) -> None:
    """Every SCPN layer resolves to the same descriptor as its chakra lookup."""
    records = client.get(f"{prefix}/chakras").json()["chakras"]
    assert len(records) == 7
    assert sorted(layer for r in records for layer in r["scpn_layers"]) == list(range(1, 17))
    for record in records:
        assert client.get(f"{prefix}/chakras/{record['id']}").json() == record
        for layer in record["scpn_layers"]:
            assert client.get(f"{prefix}/scpn-mapping/{layer}").json() == record


@pytest.mark.parametrize("prefix", _PREFIXES)
@pytest.mark.parametrize("endpoint", ["meridians/missing", "chakras/missing", "scpn-mapping/17"])
def test_missing_entry(client: TestClient, prefix: str, endpoint: str) -> None:
    """Missing catalogue links return 404 under both prefixes."""
    assert client.get(f"{prefix}/{endpoint}").status_code == 404
