# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test CGP realtime ephemeris endpoints
"""Realtime CGP routes: positions, lunar phase, aspects and their ephemeris provenance."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from fluctara.cosmic.ephemeris import EPHEMERIS_PATH_ENV, EPHEMERIS_SHA256_ENV
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.ephemeris_support import DE440S, ephemeris_settings


def _client() -> TestClient:
    c = TestClient(create_app())
    token = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {token}"
    return c


def test_realtime_status_reports_provider() -> None:
    r = _client().get("/api/v1/cgp/realtime/status")
    assert r.status_code == 200
    body = r.json()
    assert body["provider"] == "fluctara.cosmic.ephemeris"
    assert body["method"] in {"jpl_spk", "approximate"}
    assert (body["kernel"] != "") is (body["method"] == "jpl_spk")
    assert (body["kernel_state"] == "in_use") is (body["method"] == "jpl_spk")


def test_realtime_status_names_a_file_that_does_not_serve() -> None:
    """The status tells an operator that the named file is not the one that answers."""
    client, named = _client(), {EPHEMERIS_PATH_ENV: str(DE440S)}
    with ephemeris_settings(**named):
        serving = client.get("/api/v1/cgp/realtime/status").json()
    with ephemeris_settings(**named, **{EPHEMERIS_SHA256_ENV: "0" * 64}):
        refused = client.get("/api/v1/cgp/realtime/status").json()
    names = ("method", "kernel", "kernel_state")
    assert [serving[name] for name in names] == ["jpl_spk", DE440S.name, "in_use"]
    assert [refused[name] for name in names] == ["approximate", "", "unusable"]


def test_realtime_positions_contains_core_planets() -> None:
    r = _client().get("/api/v1/cgp/realtime/positions")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["ephemeris"]["source"] in {"jpl_spk", "approximate"}
    assert body["ephemeris"]["extrapolated_bodies"] == []
    assert datetime.fromisoformat(body["timestamp"]).utcoffset() == timedelta(0)
    positions = body["positions"]
    for planet in ("sun", "moon", "mercury", "venus", "mars"):
        assert planet in positions, f"missing planet {planet!r}"
        entry = positions[planet]
        assert 0 <= entry["longitude"] < 360
        assert entry["sign"]
        assert 0 <= entry["degree_in_sign"] < 30
        assert isinstance(entry["retrograde"], bool)


def test_realtime_lunar_has_phase_and_illumination() -> None:
    r = _client().get("/api/v1/cgp/realtime/lunar")
    assert r.status_code == 200
    assert r.json()["ephemeris"]["source"] in {"jpl_spk", "approximate"}
    lunar = r.json()["lunar"]
    assert 0 <= lunar["phase_angle_deg"] < 360
    assert 0 <= lunar["illumination"] <= 1
    assert lunar["phase_name"] in {
        "new_moon",
        "waxing_crescent",
        "first_quarter",
        "waxing_gibbous",
        "full_moon",
        "waning_gibbous",
        "last_quarter",
        "waning_crescent",
    }


def test_realtime_aspects_returns_list() -> None:
    r = _client().get("/api/v1/cgp/realtime/aspects")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["ephemeris"]["source"] in {"jpl_spk", "approximate"}
    assert isinstance(body["current_aspects"], list)
    # If any aspect exists it has the full shape
    for asp in body["current_aspects"]:
        assert "planet1" in asp
        assert "planet2" in asp
        assert asp["aspect_type"]
        assert asp["orb"] >= 0
        assert 0 <= asp["strength"] <= 1


def test_realtime_aspects_respects_include_minor() -> None:
    client = _client()
    full = client.get("/api/v1/cgp/realtime/aspects?include_minor=true").json()
    majors_only = client.get("/api/v1/cgp/realtime/aspects?include_minor=false").json()
    minor_types = {"quincunx", "semisextile"}
    for asp in majors_only["current_aspects"]:
        assert asp["aspect_type"] not in minor_types
    # full should contain at least as many as majors-only
    assert len(full["current_aspects"]) >= len(majors_only["current_aspects"])


def test_realtime_complete_bundles_all_sections() -> None:
    r = _client().get("/api/v1/cgp/realtime/complete")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["positions"]
    assert body["lunar"]["phase_name"]
    assert isinstance(body["current_aspects"], list)
    assert body["score"]
    assert body["ephemeris"]["source"] in {"jpl_spk", "approximate"}
