# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — XR Compat Cluster Authorisation Tests
"""Two-token authorisation tests for the /api/v3 XR compat cluster.

These reproduce and prove closure of a cross-user BOLA/IDOR on three compat
surfaces — XR immersive (``/api/v3/xr``), WebXR (``/api/v3/webxr``) and
spatial-visual (``/api/v3/spatial``). Session- and scene-scoped routes acted on
a resource addressed only by its id with no owner check, so any authenticated
caller could end, tamper with, delete or read another user's private XR/WebXR
session — including its eye-tracking and biometric (heart rate, HRV) streams —
or another caller's spatial scene. Each private resource is now owned by its
creator and returns an indistinguishable 404 to a foreign caller. Social rooms
remain an intentionally shared primitive: any account holding the opaque
``room_id`` may join, leave or read a room.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.spatialcompat as spat
import fluctara.api.v1.webxrcompat as wxr
import fluctara.api.v1.xrcompat as xr
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """Requests supply their own bearer, including deliberately anonymous requests."""
    try:
        yield TestClient(app)
    finally:
        for owner in ("alice-real-id", "mallory-real-id"):
            xr.erase_user_data(owner)
            wxr.erase_user_data(owner)
            spat.erase_user_data(owner)


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


ALICE = _auth("alice-real-id")
MALLORY = _auth("mallory-real-id")


# --------------------------------------------------------------------------- #
# XR immersive (/api/v3/xr)                                                    #
# --------------------------------------------------------------------------- #
class TestXRSessionIsolation:
    def _session(self, client: TestClient, headers: dict[str, str]) -> str:
        value: str = client.post(
            "/api/v3/xr/session/start", json={"environment": "forest_glade"}, headers=headers
        ).json()["session_id"]
        return value

    def test_start_records_owner(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/xr/session/start", json={"environment": "forest_glade"}, headers=ALICE
        )
        assert r.status_code == 200
        assert r.json()["user_id"] == "alice-real-id"

    def test_start_unknown_environment_400(self, client: TestClient) -> None:
        r = client.post("/api/v3/xr/session/start", json={"environment": "nope"}, headers=ALICE)
        assert r.status_code == 400

    def test_foreign_cannot_end(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert client.post(f"/api/v3/xr/session/{sid}/end", headers=MALLORY).status_code == 404

    def test_owner_can_end(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.post(f"/api/v3/xr/session/{sid}/end", headers=ALICE)
        assert r.status_code == 200
        assert "duration_seconds" in r.json()

    def test_missing_session_end_404(self, client: TestClient) -> None:
        assert client.post("/api/v3/xr/session/xrs_missing/end", headers=ALICE).status_code == 404

    def test_foreign_cannot_configure_spatial_audio(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.post(
            f"/api/v3/xr/session/{sid}/spatial-audio", json={"azimuth": 45.0}, headers=MALLORY
        )
        assert r.status_code == 404

    def test_owner_can_configure_spatial_audio(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.post(
            f"/api/v3/xr/session/{sid}/spatial-audio", json={"azimuth": 45.0}, headers=ALICE
        )
        assert r.status_code == 200
        assert r.json()["spatial_position"]["azimuth"] == 45.0

    def test_foreign_cannot_add_audio_source(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.post(
            f"/api/v3/xr/session/{sid}/audio-source", json={"frequency_hz": 300.0}, headers=MALLORY
        )
        assert r.status_code == 404

    def test_owner_can_add_audio_source(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.post(
            f"/api/v3/xr/session/{sid}/audio-source", json={"frequency_hz": 300.0}, headers=ALICE
        )
        assert r.status_code == 200
        assert r.json()["source_id"].startswith("src_")


class TestXREyeTrackingIsolation:
    def _session(self, client: TestClient, headers: dict[str, str]) -> str:
        value: str = client.post(
            "/api/v3/xr/session/start", json={"environment": "ocean_horizon"}, headers=headers
        ).json()["session_id"]
        return value

    def test_foreign_cannot_record(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("mallory-real-id")
        sid = self._session(client, ALICE)
        r = client.post(
            "/api/v3/xr/eye-tracking/record",
            json={"session_id": sid, "fixations": [{"duration_ms": 100}]},
            headers=MALLORY,
        )
        assert r.status_code == 404

    def test_owner_can_record_and_analyze(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-real-id")
        sid = self._session(client, ALICE)
        rec = client.post(
            "/api/v3/xr/eye-tracking/record",
            json={"session_id": sid, "fixations": [{"duration_ms": 300}, {"duration_ms": 100}]},
            headers=ALICE,
        )
        assert rec.status_code == 200
        assert rec.json()["recorded"] == 2
        an = client.get(f"/api/v3/xr/eye-tracking/{sid}/analysis", headers=ALICE)
        assert an.status_code == 200
        assert an.json()["fixation_count"] == 2
        assert an.json()["average_duration_ms"] == 200.0

    def test_owner_analysis_empty_when_no_records(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        an = client.get(f"/api/v3/xr/eye-tracking/{sid}/analysis", headers=ALICE)
        assert an.status_code == 200
        assert an.json()["fixation_count"] == 0

    def test_foreign_cannot_analyze(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert (
            client.get(f"/api/v3/xr/eye-tracking/{sid}/analysis", headers=MALLORY).status_code
            == 404
        )


class TestXRStaticAndRooms:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Counts of sessions and rooms across the platform are operator state."""
        assert client.get("/api/v3/xr/status", headers=ALICE).status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "xr-operator")
        assert client.get("/api/v3/xr/status", headers=_auth("xr-operator")).status_code == 200

    def test_list_environments(self, client: TestClient) -> None:
        r = client.get("/api/v3/xr/environments", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["environments"]

    def test_get_environment_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/xr/environments/forest_glade", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["env_id"] == "forest_glade"

    def test_get_environment_missing_404(self, client: TestClient) -> None:
        assert client.get("/api/v3/xr/environments/nope", headers=ALICE).status_code == 404

    def test_room_is_shared_any_user_may_join(self, client: TestClient) -> None:
        rid = client.post(
            "/api/v3/xr/social/room/create",
            json={"name": "Lounge", "max_participants": 4},
            headers=ALICE,
        ).json()["room_id"]
        j = client.post(f"/api/v3/xr/social/room/{rid}/join", headers=MALLORY)
        assert j.status_code == 200
        assert "mallory-real-id" in j.json()["participants"]

    def test_room_join_is_idempotent(self, client: TestClient) -> None:
        rid = client.post(
            "/api/v3/xr/social/room/create",
            json={"name": "Lounge", "max_participants": 4},
            headers=ALICE,
        ).json()["room_id"]
        j = client.post(f"/api/v3/xr/social/room/{rid}/join", headers=ALICE)
        assert j.json()["participants"].count("alice-real-id") == 1

    def test_room_join_missing_404(self, client: TestClient) -> None:
        assert (
            client.post("/api/v3/xr/social/room/room_missing/join", headers=ALICE).status_code
            == 404
        )

    def test_room_join_full_409(self, client: TestClient) -> None:
        rid = client.post(
            "/api/v3/xr/social/room/create",
            json={"name": "Solo", "max_participants": 1},
            headers=ALICE,
        ).json()["room_id"]
        assert client.post(f"/api/v3/xr/social/room/{rid}/join", headers=MALLORY).status_code == 409


# --------------------------------------------------------------------------- #
# WebXR (/api/v3/webxr)                                                        #
# --------------------------------------------------------------------------- #
class TestWebXRSessionIsolation:
    def _session(self, client: TestClient, headers: dict[str, str]) -> str:
        value: str = client.post(
            "/api/v3/webxr/session/create", json={"environment": "calm_room"}, headers=headers
        ).json()["session_id"]
        return value

    def test_create_records_owner(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/session/create", json={"environment": "calm_room"}, headers=ALICE
        )
        assert r.status_code == 200
        assert r.json()["user_id"] == "alice-real-id"

    def test_create_unknown_environment_400(self, client: TestClient) -> None:
        r = client.post("/api/v3/webxr/session/create", json={"environment": "nope"}, headers=ALICE)
        assert r.status_code == 400

    def test_foreign_cannot_get(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert client.get(f"/api/v3/webxr/session/{sid}", headers=MALLORY).status_code == 404

    def test_owner_can_get(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        r = client.get(f"/api/v3/webxr/session/{sid}", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["user_id"] == "alice-real-id"

    def test_missing_get_404(self, client: TestClient) -> None:
        assert client.get("/api/v3/webxr/session/wxs_missing", headers=ALICE).status_code == 404

    def test_foreign_cannot_start_or_stop(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert client.post(f"/api/v3/webxr/session/{sid}/start", headers=MALLORY).status_code == 404
        assert client.post(f"/api/v3/webxr/session/{sid}/stop", headers=MALLORY).status_code == 404

    def test_owner_start_then_stop_has_duration(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert (
            client.post(f"/api/v3/webxr/session/{sid}/start", headers=ALICE).json()["started_at"]
            is not None
        )
        stop = client.post(f"/api/v3/webxr/session/{sid}/stop", headers=ALICE)
        assert stop.status_code == 200
        assert "duration_seconds" in stop.json()

    def test_owner_stop_without_start_omits_duration(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        stop = client.post(f"/api/v3/webxr/session/{sid}/stop", headers=ALICE)
        assert stop.status_code == 200
        assert "duration_seconds" not in stop.json()

    def test_foreign_cannot_record_any_stream(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("mallory-real-id")
        sid = self._session(client, ALICE)
        pose = {"position": [0.0, 0.0, 0.0], "orientation": [0.0, 0.0, 0.0, 1.0]}
        eye = {"gaze_origin": [0.0, 0.0, 0.0], "gaze_direction": [0.0, 0.0, 1.0]}
        assert (
            client.post(f"/api/v3/webxr/session/{sid}/pose", json=pose, headers=MALLORY).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v3/webxr/session/{sid}/hand", json={"hand": "left"}, headers=MALLORY
            ).status_code
            == 404
        )
        assert (
            client.post(f"/api/v3/webxr/session/{sid}/eye", json=eye, headers=MALLORY).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v3/webxr/session/{sid}/biometrics",
                json={"heart_rate": 60.0},
                headers=MALLORY,
            ).status_code
            == 404
        )

        counts = client.get(f"/api/v3/webxr/session/{sid}/visualization", headers=ALICE).json()
        assert counts["eye_samples"] == counts["biometric_samples"] == 0
        assert counts["pose_samples"] == counts["hand_samples"] == 0

    def test_owner_can_record_all_streams(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-real-id")
        sid = self._session(client, ALICE)
        pose = {"position": [0.0, 0.0, 0.0], "orientation": [0.0, 0.0, 0.0, 1.0]}
        eye = {"gaze_origin": [0.0, 0.0, 0.0], "gaze_direction": [0.0, 0.0, 1.0]}
        assert (
            client.post(f"/api/v3/webxr/session/{sid}/pose", json=pose, headers=ALICE).json()[
                "total_pose_samples"
            ]
            == 1
        )
        assert (
            client.post(
                f"/api/v3/webxr/session/{sid}/hand", json={"hand": "right"}, headers=ALICE
            ).json()["total_hand_samples"]
            == 1
        )
        assert (
            client.post(f"/api/v3/webxr/session/{sid}/eye", json=eye, headers=ALICE).json()[
                "total_eye_samples"
            ]
            == 1
        )
        assert (
            client.post(
                f"/api/v3/webxr/session/{sid}/biometrics",
                json={"heart_rate": 60.0, "hrv_rmssd": 40.0},
                headers=ALICE,
            ).json()["total_biometric_samples"]
            == 1
        )

    def test_foreign_cannot_get_visualization(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert (
            client.get(f"/api/v3/webxr/session/{sid}/visualization", headers=MALLORY).status_code
            == 404
        )

    def test_owner_can_get_visualization(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        pose = {"position": [0.0, 0.0, 0.0], "orientation": [0.0, 0.0, 0.0, 1.0]}
        client.post(f"/api/v3/webxr/session/{sid}/pose", json=pose, headers=ALICE)
        r = client.get(f"/api/v3/webxr/session/{sid}/visualization", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["pose_samples"] == 1

    def test_foreign_cannot_delete(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert client.delete(f"/api/v3/webxr/session/{sid}", headers=MALLORY).status_code == 404
        # the session is untouched for its owner
        assert client.get(f"/api/v3/webxr/session/{sid}", headers=ALICE).status_code == 200

    def test_owner_can_delete(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        assert (
            client.delete(f"/api/v3/webxr/session/{sid}", headers=ALICE).json()["deleted"] is True
        )
        assert client.get(f"/api/v3/webxr/session/{sid}", headers=ALICE).status_code == 404

    def test_missing_delete_404(self, client: TestClient) -> None:
        assert client.delete("/api/v3/webxr/session/wxs_missing", headers=ALICE).status_code == 404


class TestWebXRStaticAndRooms:
    def test_status_counts_only_active(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        running = client.post(
            "/api/v3/webxr/session/create", json={"environment": "calm_room"}, headers=ALICE
        ).json()["session_id"]
        stopped = client.post(
            "/api/v3/webxr/session/create", json={"environment": "calm_room"}, headers=ALICE
        ).json()["session_id"]
        client.post(f"/api/v3/webxr/session/{stopped}/start", headers=ALICE)
        client.post(f"/api/v3/webxr/session/{stopped}/stop", headers=ALICE)
        assert client.get("/api/v3/webxr/status", headers=ALICE).status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "xr-operator")
        r = client.get("/api/v3/webxr/status", headers=_auth("xr-operator"))
        assert r.status_code == 200
        assert r.json()["active_sessions"] == 1
        assert running  # the running session is the one counted

    def test_list_environments(self, client: TestClient) -> None:
        r = client.get("/api/v3/webxr/environments", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["environments"]

    def test_room_shared_join_get_leave(self, client: TestClient) -> None:
        rid = client.post(
            "/api/v3/webxr/room/create",
            json={"name": "Hall", "max_participants": 3},
            headers=ALICE,
        ).json()["room_id"]
        j = client.post("/api/v3/webxr/room/join", json={"room_id": rid}, headers=MALLORY)
        assert j.status_code == 200
        assert "mallory-real-id" in j.json()["participants"]
        assert client.get(f"/api/v3/webxr/room/{rid}", headers=MALLORY).status_code == 200
        lv = client.post("/api/v3/webxr/room/leave", json={"room_id": rid}, headers=MALLORY)
        assert lv.status_code == 200
        assert "mallory-real-id" not in lv.json()["participants"]

    def test_room_join_is_idempotent(self, client: TestClient) -> None:
        rid = client.post(
            "/api/v3/webxr/room/create",
            json={"name": "Hall", "max_participants": 3},
            headers=ALICE,
        ).json()["room_id"]
        j = client.post("/api/v3/webxr/room/join", json={"room_id": rid}, headers=ALICE)
        assert j.json()["participants"].count("alice-real-id") == 1

    def test_room_join_full_409(self, client: TestClient) -> None:
        rid = client.post(
            "/api/v3/webxr/room/create",
            json={"name": "Solo", "max_participants": 1},
            headers=ALICE,
        ).json()["room_id"]
        assert (
            client.post(
                "/api/v3/webxr/room/join", json={"room_id": rid}, headers=MALLORY
            ).status_code
            == 409
        )

    def test_room_join_missing_404(self, client: TestClient) -> None:
        assert (
            client.post(
                "/api/v3/webxr/room/join", json={"room_id": "wxr_missing"}, headers=ALICE
            ).status_code
            == 404
        )

    def test_room_leave_missing_404(self, client: TestClient) -> None:
        assert (
            client.post(
                "/api/v3/webxr/room/leave", json={"room_id": "wxr_missing"}, headers=ALICE
            ).status_code
            == 404
        )

    def test_room_leave_non_member_is_noop(self, client: TestClient) -> None:
        rid = client.post(
            "/api/v3/webxr/room/create",
            json={"name": "Hall", "max_participants": 3},
            headers=ALICE,
        ).json()["room_id"]
        lv = client.post("/api/v3/webxr/room/leave", json={"room_id": rid}, headers=MALLORY)
        assert lv.status_code == 200
        assert "mallory-real-id" not in lv.json()["participants"]

    def test_room_get_missing_404(self, client: TestClient) -> None:
        assert client.get("/api/v3/webxr/room/wxr_missing", headers=ALICE).status_code == 404


# --------------------------------------------------------------------------- #
# Spatial visual (/api/v3/spatial)                                            #
# --------------------------------------------------------------------------- #
class TestSpatialSceneIsolation:
    def _scene(self, client: TestClient, headers: dict[str, str]) -> str:
        value: str = client.post(
            "/api/v3/spatial/scene/create",
            json={"geometry": "flower_of_life", "color_palette": "ethereal"},
            headers=headers,
        ).json()["scene_id"]
        return value

    def test_create_keeps_owner_off_the_wire(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/scene/create",
            json={"geometry": "merkaba", "color_palette": "solar"},
            headers=ALICE,
        )
        assert r.status_code == 200
        assert r.json()["scene_id"].startswith("scn_")
        assert "user_id" not in r.json()

    def test_create_unknown_geometry_400(self, client: TestClient) -> None:
        r = client.post("/api/v3/spatial/scene/create", json={"geometry": "nope"}, headers=ALICE)
        assert r.status_code == 400

    def test_create_unknown_palette_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/scene/create",
            json={"geometry": "torus", "color_palette": "nope"},
            headers=ALICE,
        )
        assert r.status_code == 400

    def test_foreign_cannot_get(self, client: TestClient) -> None:
        sid = self._scene(client, ALICE)
        assert client.get(f"/api/v3/spatial/scene/{sid}", headers=MALLORY).status_code == 404

    def test_owner_can_get(self, client: TestClient) -> None:
        sid = self._scene(client, ALICE)
        assert client.get(f"/api/v3/spatial/scene/{sid}", headers=ALICE).status_code == 200

    def test_missing_get_404(self, client: TestClient) -> None:
        assert client.get("/api/v3/spatial/scene/scn_missing", headers=ALICE).status_code == 404

    def test_foreign_cannot_animate(self, client: TestClient) -> None:
        sid = self._scene(client, ALICE)
        r = client.post(
            f"/api/v3/spatial/scene/{sid}/animate", json={"delta_time": 1.0}, headers=MALLORY
        )
        assert r.status_code == 404

    def test_owner_can_animate(self, client: TestClient) -> None:
        sid = self._scene(client, ALICE)
        r = client.post(
            f"/api/v3/spatial/scene/{sid}/animate", json={"delta_time": 2.0}, headers=ALICE
        )
        assert r.status_code == 200
        assert r.json()["frame"] == 1
        assert r.json()["elapsed_seconds"] == 2.0


class TestSpatialStatic:
    def test_status(self, client: TestClient) -> None:
        assert client.get("/api/v3/spatial/status", headers=ALICE).status_code == 200

    def test_geometry_types(self, client: TestClient) -> None:
        r = client.get("/api/v3/spatial/geometry/types", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["types"]

    def test_generate_geometry_ok(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/geometry/generate",
            json={"geometry_type": "torus", "resolution": 32},
            headers=ALICE,
        )
        assert r.status_code == 200
        assert r.json()["vertex_count"] == 32 * 32

    def test_generate_geometry_unknown_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/spatial/geometry/generate", json={"geometry_type": "nope"}, headers=ALICE
        )
        assert r.status_code == 400

    def test_palettes(self, client: TestClient) -> None:
        r = client.get("/api/v3/spatial/palettes", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["palettes"]
