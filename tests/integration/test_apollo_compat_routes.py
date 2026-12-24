# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apollo Compat Routes Tests
"""Contract tests for the nine Apollo Neuro standalone-compat routes.

Apollo Neuro cannot be reached (no published protocol): scans find nothing, connecting
and vibes answer 501 with the catalogue requirement, ids are 404, and the vibe list and
recommendation table remain fixed reference data that says how it chooses.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType

_E = "/api/v1/apollo"
_REQUIREMENT = DEVICE_CATALOG[DeviceType.APOLLO_NEURO].paths[0].requirement


class TestApolloCompat:
    """Device operations are refused; reference data stays."""

    def test_scan_finds_nothing_and_says_why(self, client: TestClient) -> None:
        """A scan is empty with the catalogue status and requirement."""
        r = client.post(f"{_E}/scan")
        assert r.status_code == 200
        assert r.json() == {
            "devices": [],
            "count": 0,
            "integration": "not_integrated",
            "requirement": _REQUIREMENT,
        }

    def test_connect_is_refused_without_echoing_the_address(self, client: TestClient) -> None:
        """Connecting answers 501 and does not repeat the address."""
        r = client.post(f"{_E}/connect", json={"device_address": "12:34:56:78:9A:BC"})
        assert r.status_code == 501
        assert r.json()["provider"] == "apollo_neuro"
        assert r.json()["requirement"] == _REQUIREMENT
        assert "12:34:56" not in r.text

    def test_vibe_start_is_refused_after_validation(self, client: TestClient) -> None:
        """An unknown vibe is 400; a known vibe answers 501."""
        bogus = client.post(f"{_E}/vibe/start", json={"vibe": "BOGUS"})
        assert bogus.status_code == 400
        assert bogus.json() == {"detail": "Unknown vibe: BOGUS"}
        known = client.post(
            f"{_E}/vibe/start", json={"vibe": "energy", "intensity": 0.5, "duration_minutes": 10}
        )
        assert known.status_code == 501
        assert known.json()["provider"] == "apollo_neuro"

    def test_disconnect(self, client: TestClient) -> None:
        """A named device is 404; disconnecting all removes nothing."""
        assert client.post(f"{_E}/disconnect?device_id=ap_x").status_code == 404
        r = client.post(f"{_E}/disconnect")
        assert r.status_code == 200
        assert r.json() == {"disconnected": True, "removed_count": 0}

    def test_sessions_are_not_found(self, client: TestClient) -> None:
        """Stop, intensity and session lookup are 404."""
        assert client.post(f"{_E}/vibe/stop", json={"session_id": "avs_x"}).status_code == 404
        r = client.post(f"{_E}/intensity", json={"session_id": "avs_x", "intensity": 0.2})
        assert r.status_code == 404
        assert r.json() == {"detail": "Session not found"}
        assert client.get(f"{_E}/session/avs_x").status_code == 404

    def test_vibes_are_reference_data(self, client: TestClient) -> None:
        """The seven vibe entries are listed."""
        r = client.get(f"{_E}/vibes")
        assert r.status_code == 200
        ids = [v["id"] for v in r.json()["vibes"]]
        assert len(ids) == 7
        assert "sleep_renew" in ids

    def test_recommend_states_its_basis(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """HRV needs consent even though the recommendation uses only state and time."""
        path = f"{_E}/recommend"
        context = {"state": "stressed", "time_of_day": "evening"}
        plain = client.post(path, json=context)
        assert plain.status_code == 200
        assert plain.json()["context"]["hrv"] is None

        payload = {**context, "hrv": 40}
        refused = client.post(path, json=payload)
        assert refused.status_code == 403
        assert refused.json()["detail"]["reason"] == "missing_grant"

        grant_biometrics("test_user")
        r = client.post(path, json=payload)
        assert r.status_code == 200
        body = r.json()
        assert body["recommended_vibe"] == plain.json()["recommended_vibe"]
        assert body["vibe_details"] == plain.json()["vibe_details"]
        assert body["basis"] == plain.json()["basis"]
        assert body["recommended_vibe"] == "relax_unwind"
        assert body["context"]["hrv"] == 40
        assert "hrv and stress are not used" in body["basis"]

    def test_recommend_falls_back_for_unlisted_state(self, client: TestClient) -> None:
        """An unlisted combination falls back to clear_focused."""
        r = client.get(f"{_E}/recommend", params={"state": "unknown", "time_of_day": "morning"})
        assert r.json()["recommended_vibe"] == "clear_focused"
