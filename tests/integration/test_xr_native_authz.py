# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native XR (immersive + webxr) Authorisation Tests
"""Two-token authorisation tests for the native /api/v1 XR surfaces.

These reproduce and prove closure of a cross-user session BOLA on the native
immersive (``/api/v1/immersive``) and WebXR (``/api/v1/webxr``) surfaces:
sessions were minted per caller in a module-global store with no owner concept,
so any authenticated caller could — by id — enumerate, read, stop or end another
user's session (session enumeration + tamper/DoS; the payload is benign
experience config, not sensitive data). Each session is now owned by its creator
and returns an indistinguishable 404 to a foreign caller. Rooms remain an
intentionally shared primitive. Static reference / mapping routes are covered
here too for completeness.
"""

from __future__ import annotations

import sys
import types

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.immersive as imm
import fluctara.api.v1.webxr as wx
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Header-less: every request carries its own bearer so we can wield two
    # distinct identities against the surfaces.
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    imm._inmem = None
    imm._session_owner.clear()
    wx._sessions.clear()
    wx._rooms.clear()
    wx._session_owner.clear()


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


ALICE = _auth("alice-real-id")
MALLORY = _auth("mallory-real-id")


# --------------------------------------------------------------------------- #
# immersive (/api/v1/immersive)                                               #
# --------------------------------------------------------------------------- #
class TestImmersiveSessionIsolation:
    def _session(self, client: TestClient, headers: dict[str, str]) -> str:
        return client.post("/api/v1/immersive/sessions/start", json={}, headers=headers).json()[
            "session_id"
        ]

    def test_start_records_owner(self, client: TestClient) -> None:
        r = client.post("/api/v1/immersive/sessions/start", json={}, headers=ALICE)
        assert r.status_code == 200
        assert imm._session_owner[r.json()["session_id"]] == "alice-real-id"

    def test_foreign_cannot_stop(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert (
            client.post(f"/api/v1/immersive/sessions/{sid}/stop", headers=MALLORY).status_code
            == 404
        )

    def test_owner_can_stop(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.post(f"/api/v1/immersive/sessions/{sid}/stop", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["ended_at"] is not None

    def test_missing_stop_404(self, client: TestClient) -> None:
        assert client.post("/api/v1/immersive/sessions/nope/stop", headers=ALICE).status_code == 404

    def test_list_scoped_to_owner(self, client: TestClient) -> None:
        self._session(client, ALICE)
        self._session(client, ALICE)
        mine = client.get("/api/v1/immersive/sessions", headers=ALICE).json()["sessions"]
        assert len(mine) == 2
        foreign = client.get("/api/v1/immersive/sessions", headers=MALLORY).json()["sessions"]
        assert foreign == []


class TestImmersiveStateless:
    def test_noise_generate(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/immersive/noise/generate",
            json={"color": "pink", "duration_s": 0.1},
            headers=ALICE,
        )
        assert r.status_code == 200
        assert r.json()["color"] == "pink"

    def test_noise_types(self, client: TestClient) -> None:
        r = client.get("/api/v1/immersive/noise/types", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["types"]

    def test_spatial_compute(self, client: TestClient) -> None:
        r = client.post("/api/v1/immersive/spatial/compute", json={"azimuth": 90.0}, headers=ALICE)
        assert r.status_code == 200
        assert "gain_l" in r.json()

    def test_list_journeys(self, client: TestClient) -> None:
        r = client.get("/api/v1/immersive/journeys", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["journeys"]

    def test_get_journey_found(self, client: TestClient) -> None:
        jid = client.get("/api/v1/immersive/journeys", headers=ALICE).json()["journeys"][0][
            "journey_id"
        ]
        r = client.get(f"/api/v1/immersive/journeys/{jid}", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["journey_id"] == jid

    def test_get_journey_missing_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/immersive/journeys/nope", headers=ALICE).status_code == 404


# --------------------------------------------------------------------------- #
# webxr (/api/v1/webxr)                                                        #
# --------------------------------------------------------------------------- #
class TestWebXRSessionIsolation:
    def _session(self, client: TestClient, headers: dict[str, str]) -> str:
        return client.post(
            "/api/v1/webxr/sessions", json={"session_type": "immersive_vr"}, headers=headers
        ).json()["session_id"]

    def test_create_records_owner(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert wx._session_owner[sid] == "alice-real-id"

    def test_create_without_body_defaults(self, client: TestClient) -> None:
        r = client.post("/api/v1/webxr/sessions", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["session_type"] == "immersive_vr"

    def test_foreign_cannot_get(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert client.get(f"/api/v1/webxr/sessions/{sid}", headers=MALLORY).status_code == 404

    def test_owner_can_get(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert client.get(f"/api/v1/webxr/sessions/{sid}", headers=ALICE).status_code == 200

    def test_missing_get_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/webxr/sessions/nope", headers=ALICE).status_code == 404

    def test_foreign_cannot_read_audio_sources(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert (
            client.get(f"/api/v1/webxr/sessions/{sid}/audio-sources", headers=MALLORY).status_code
            == 404
        )

    def test_owner_can_read_audio_sources(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.get(f"/api/v1/webxr/sessions/{sid}/audio-sources", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["audio_sources"] == []

    def test_foreign_cannot_end(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert client.post(f"/api/v1/webxr/sessions/{sid}/end", headers=MALLORY).status_code == 404
        # untouched for its owner
        assert (
            client.get(f"/api/v1/webxr/sessions/{sid}", headers=ALICE).json()["status"] == "active"
        )

    def test_owner_can_end(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.post(f"/api/v1/webxr/sessions/{sid}/end", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["status"] == "ended"

    def test_list_scoped_to_owner(self, client: TestClient) -> None:
        self._session(client, ALICE)
        assert len(client.get("/api/v1/webxr/sessions", headers=ALICE).json()["sessions"]) == 1
        assert client.get("/api/v1/webxr/sessions", headers=MALLORY).json()["sessions"] == []


class TestWebXRStaticAndMapping:
    def test_status(self, client: TestClient) -> None:
        assert client.get("/api/v1/webxr/status", headers=ALICE).status_code == 200

    def test_list_environments(self, client: TestClient) -> None:
        r = client.get("/api/v1/webxr/environments", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["environments"]

    def test_get_environment_found(self, client: TestClient) -> None:
        r = client.get("/api/v1/webxr/environments/metatron_cave", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["id"] == "metatron_cave"

    def test_get_environment_missing_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/webxr/environments/nope", headers=ALICE).status_code == 404

    def test_list_visualizations(self, client: TestClient) -> None:
        r = client.get("/api/v1/webxr/visualizations", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["visualizations"]

    def test_mapping_rust_present(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stub = types.ModuleType("fluctara_engine")
        stub.py_map_metatron_xr = lambda radius: [  # type: ignore[attr-defined]
            {"x": radius, "y": 0.0, "z": 0.0}
        ]
        monkeypatch.setitem(sys.modules, "fluctara_engine", stub)
        r = client.post("/api/v1/webxr/mapping", json={"radius": 2.0}, headers=ALICE)
        assert r.status_code == 200
        assert r.json()["pattern"] == "metatron"
        assert r.json()["nodes"] == [{"x": 2.0, "y": 0.0, "z": 0.0}]

    def test_mapping_rust_absent(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        # A None entry in sys.modules forces `import fluctara_engine` to raise
        # ImportError deterministically, whether or not the Rust wheel is built.
        monkeypatch.setitem(sys.modules, "fluctara_engine", None)
        r = client.post("/api/v1/webxr/mapping", json={"radius": 2.0}, headers=ALICE)
        assert r.status_code == 200
        assert "error" in r.json()


class TestWebXRRoomsShared:
    def test_room_lifecycle_is_shared(self, client: TestClient) -> None:
        rid = client.post("/api/v1/webxr/rooms", json={"room_name": "Hall"}, headers=ALICE).json()[
            "room_id"
        ]
        # any authenticated account may read + join + leave the shared room
        assert client.get("/api/v1/webxr/rooms", headers=MALLORY).status_code == 200
        assert client.get(f"/api/v1/webxr/rooms/{rid}/state", headers=MALLORY).status_code == 200
        j = client.post(
            f"/api/v1/webxr/rooms/{rid}/join", json={"session_id": "s-m"}, headers=MALLORY
        )
        assert j.status_code == 200
        assert client.get(f"/api/v1/webxr/rooms/{rid}/state", headers=ALICE).json()[
            "participants"
        ] == ["s-m"]
        lv = client.post(
            f"/api/v1/webxr/rooms/{rid}/leave", json={"session_id": "s-m"}, headers=MALLORY
        )
        assert lv.status_code == 200

    def test_leave_non_member_is_noop(self, client: TestClient) -> None:
        rid = client.post("/api/v1/webxr/rooms", json={"room_name": "Hall"}, headers=ALICE).json()[
            "room_id"
        ]
        lv = client.post(
            f"/api/v1/webxr/rooms/{rid}/leave", json={"session_id": "not-in"}, headers=ALICE
        )
        assert lv.status_code == 200
        assert lv.json()["left"] is True

    def test_room_state_missing_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/webxr/rooms/nope/state", headers=ALICE).status_code == 404

    def test_join_missing_404(self, client: TestClient) -> None:
        r = client.post("/api/v1/webxr/rooms/nope/join", json={"session_id": "s1"}, headers=ALICE)
        assert r.status_code == 404

    def test_leave_missing_404(self, client: TestClient) -> None:
        r = client.post("/api/v1/webxr/rooms/nope/leave", json={"session_id": "s1"}, headers=ALICE)
        assert r.status_code == 404
