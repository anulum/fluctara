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

import asyncio
import sys
import types
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.api.v1.immersive as imm
import fluctara.api.v1.webxr as webxr_api
from fluctara.api.v1.audio import ENGINE_UNAVAILABLE
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
# The webxr surface is ORM-backed; give it an isolated in-memory database.
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Header-less: every request carries its own bearer so we can wield two
    # distinct identities against the surfaces.
    return TestClient(_app)


@pytest.fixture(autouse=True)
def reset_state() -> None:
    imm._inmem = None
    imm._session_owner.clear()
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


ALICE = _auth("alice-real-id")
MALLORY = _auth("mallory-real-id")


# --------------------------------------------------------------------------- #
# immersive (/api/v1/immersive)                                               #
# --------------------------------------------------------------------------- #
class TestImmersiveSessionIsolation:
    def _session(self, client: TestClient, headers: dict[str, str]) -> str:
        value: str = client.post(
            "/api/v1/immersive/sessions/start", json={}, headers=headers
        ).json()["session_id"]
        return value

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

    def test_noise_generate_refuses_an_unknown_colour(self, client: TestClient) -> None:
        """An unknown colour is a 422, not white noise reported under its name."""
        r = client.post(
            "/api/v1/immersive/noise/generate",
            json={"color": "purple", "duration_s": 0.1},
            headers=ALICE,
        )
        assert r.status_code == 422

    def test_noise_generate_serves_every_listed_colour(self, client: TestClient) -> None:
        """Every colour the catalogue lists is accepted and echoed by the generator."""
        types = client.get("/api/v1/immersive/noise/types", headers=ALICE).json()["types"]
        for entry in types:
            r = client.post(
                "/api/v1/immersive/noise/generate",
                json={"color": entry["color"], "duration_s": 0.05},
                headers=ALICE,
            )
            assert r.status_code == 200, entry
            assert r.json()["color"] == entry["color"]

    def test_noise_request_colours_equal_the_renderer(self) -> None:
        """The request model's literal stays equal to the renderer's colours."""
        from typing import get_args

        from fluctara.api.v1.immersive import NoiseColourName
        from fluctara.immersive.immersive_audio import NoiseColour

        assert list(get_args(NoiseColourName)) == [c.value for c in NoiseColour]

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
        value: str = client.post(
            "/api/v1/webxr/sessions", json={"session_type": "immersive_vr"}, headers=headers
        ).json()["session_id"]
        return value

    def test_create_records_owner(self, client: TestClient) -> None:
        sid = self._session(client, ALICE)
        # Owner lives in the GenericStore.user_id column, not the payload.
        with _TestSession() as db:
            from fluctara.db.models import GenericStore

            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "webxr",
                    GenericStore.entity_type == "session",
                    GenericStore.entity_id == sid,
                )
                .one()
            )
            assert row.user_id == "alice-real-id"

    def test_create_without_body_defaults(self, client: TestClient) -> None:
        r = client.post("/api/v1/webxr/sessions", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["session_type"] == "immersive_vr"
        assert (
            client.post(
                "/api/v1/webxr/sessions", json={"session_type": "   "}, headers=ALICE
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/webxr/sessions", json={"session_type": 123}, headers=ALICE
            ).status_code
            == 422
        )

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
        direct = asyncio.run(webxr_api.get_environment("metatron_cave"))
        assert direct is not webxr_api._environments["metatron_cave"]
        direct["name"] = "tampered"
        assert webxr_api._environments["metatron_cave"]["name"] == "Metatron Cave"
        listed = asyncio.run(webxr_api.list_environments())["environments"]
        assert all(item is not webxr_api._environments[item["id"]] for item in listed)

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
        monkeypatch.setattr(
            stub,
            "py_map_metatron_xr",
            lambda radius: [{"x": radius, "y": 0.0, "z": 0.0}],
            raising=False,
        )
        monkeypatch.setitem(sys.modules, "fluctara_engine", stub)
        r = client.post("/api/v1/webxr/mapping", json={"radius": 2.0}, headers=ALICE)
        assert r.status_code == 200
        assert r.json()["pattern"] == "metatron"
        assert r.json()["nodes"] == [{"x": 2.0, "y": 0.0, "z": 0.0}]

    def test_mapping_refuses_a_pattern_the_engine_does_not_map(self, client: TestClient) -> None:
        """Only Metatron is mapped; another pattern is refused, naming the supported one."""
        r = client.post(
            "/api/v1/webxr/mapping", json={"radius": 2.0, "pattern": "flower"}, headers=ALICE
        )
        assert r.status_code == 422
        assert "'metatron'" in r.json()["detail"][0]["msg"]
        assert (
            client.post("/api/v1/webxr/mapping", json={"radius": True}, headers=ALICE).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/webxr/mapping",
                content='{"radius": 1e309}',
                headers={**ALICE, "Content-Type": "application/json"},
            ).status_code
            == 422
        )

    def test_mapping_rust_absent(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        # A None entry in sys.modules forces `import fluctara_engine` to raise
        # ImportError deterministically, whether or not the Rust wheel is built.
        monkeypatch.setitem(sys.modules, "fluctara_engine", None)
        r = client.post("/api/v1/webxr/mapping", json={"radius": 2.0}, headers=ALICE)
        assert r.status_code == 503
        assert r.json() == {"detail": ENGINE_UNAVAILABLE}


try:
    import fluctara_engine

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


@pytest.mark.skipif(not _HAS_RUST, reason="Rust extension not built")
class TestWebXRMappingNative:
    """The route against the compiled engine, without a stub module."""

    def test_mapping_uses_the_registered_engine_binding(self, client: TestClient) -> None:
        """The engine exports the mapper the route imports, and the route returns its nodes.

        Before the binding was registered the stubbed tests passed while the real
        engine lacked the function, so every call answered with an error.
        """
        assert callable(getattr(fluctara_engine, "py_map_metatron_xr", None))
        r = client.post("/api/v1/webxr/mapping", json={"radius": 3.0}, headers=ALICE)
        assert r.status_code == 200
        body = r.json()
        assert body["pattern"] == "metatron"
        assert body["nodes"][0] == {
            "id": "core",
            "azimuth": 0.0,
            "elevation": 0.0,
            "distance": 0.0,
            "frequency_hz": 136.1,
        }
        assert [
            (node["id"], node["azimuth"], node["elevation"], node["distance"], node["frequency_hz"])
            for node in body["nodes"][1:]
        ] == [(f"vertex_{i}", 60.0 * i, 0.0, 3.0, 432.0) for i in range(6)]


class TestWebXRRoomsShared:
    """Rooms are shared, but an account joins or leaves them only with its own session."""

    def _room(self, client: TestClient) -> str:
        """Create a room as alice and return its id."""
        rid: str = client.post(
            "/api/v1/webxr/rooms", json={"room_name": "Hall"}, headers=ALICE
        ).json()["room_id"]
        return rid

    def _session(self, client: TestClient, headers: dict[str, str]) -> str:
        """Create a WebXR session for the caller and return its id."""
        sid: str = client.post("/api/v1/webxr/sessions", headers=headers).json()["session_id"]
        return sid

    def test_room_lifecycle_is_shared(self, client: TestClient) -> None:
        """Any account reads the room and joins and leaves it with its own session."""
        rid = self._room(client)
        mallory_sid = self._session(client, MALLORY)
        assert client.get("/api/v1/webxr/rooms", headers=MALLORY).status_code == 200
        assert client.get(f"/api/v1/webxr/rooms/{rid}/state", headers=MALLORY).status_code == 200
        j = client.post(
            f"/api/v1/webxr/rooms/{rid}/join", json={"session_id": mallory_sid}, headers=MALLORY
        )
        assert j.status_code == 200
        assert client.get(f"/api/v1/webxr/rooms/{rid}/state", headers=ALICE).json()[
            "participants"
        ] == [mallory_sid]
        lv = client.post(
            f"/api/v1/webxr/rooms/{rid}/leave", json={"session_id": mallory_sid}, headers=MALLORY
        )
        assert lv.status_code == 200
        assert (
            client.get(f"/api/v1/webxr/rooms/{rid}/state", headers=ALICE).json()["participants"]
            == []
        )
        assert (
            client.post("/api/v1/webxr/rooms", json={"room_name": "   "}, headers=ALICE).status_code
            == 422
        )
        assert (
            client.post("/api/v1/webxr/rooms", json={"room_name": 42}, headers=ALICE).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/webxr/rooms/{rid}/join", json={"session_id": "  "}, headers=ALICE
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/webxr/rooms/{rid}/leave", json={"session_id": ""}, headers=ALICE
            ).status_code
            == 422
        )

    def test_another_accounts_session_cannot_be_joined_or_taken_out(
        self, client: TestClient
    ) -> None:
        """Mallory can neither put alice's session in a room nor take it out: both are 404."""
        rid = self._room(client)
        alice_sid = self._session(client, ALICE)
        joined = client.post(
            f"/api/v1/webxr/rooms/{rid}/join", json={"session_id": alice_sid}, headers=MALLORY
        )
        assert joined.status_code == 404
        assert joined.json()["detail"] == "Session not found"
        assert (
            client.get(f"/api/v1/webxr/rooms/{rid}/state", headers=ALICE).json()["participants"]
            == []
        )
        assert (
            client.post(
                f"/api/v1/webxr/rooms/{rid}/join", json={"session_id": alice_sid}, headers=ALICE
            ).status_code
            == 200
        )
        taken_out = client.post(
            f"/api/v1/webxr/rooms/{rid}/leave", json={"session_id": alice_sid}, headers=MALLORY
        )
        assert taken_out.status_code == 404
        assert taken_out.json()["detail"] == "Session not found"
        assert client.get(f"/api/v1/webxr/rooms/{rid}/state", headers=ALICE).json()[
            "participants"
        ] == [alice_sid]

    def test_an_unknown_session_is_the_same_404(self, client: TestClient) -> None:
        """A session id nobody owns answers exactly like another account's session."""
        rid = self._room(client)
        for action in ("join", "leave"):
            r = client.post(
                f"/api/v1/webxr/rooms/{rid}/{action}", json={"session_id": "s-m"}, headers=MALLORY
            )
            assert (r.status_code, r.json()["detail"]) == (404, "Session not found")

    def test_leave_non_member_is_noop(self, client: TestClient) -> None:
        """Leaving a room the caller's session is not in changes nothing."""
        rid = self._room(client)
        sid = self._session(client, ALICE)
        lv = client.post(
            f"/api/v1/webxr/rooms/{rid}/leave", json={"session_id": sid}, headers=ALICE
        )
        assert lv.status_code == 200
        assert lv.json()["left"] is True

    def test_room_state_missing_404(self, client: TestClient) -> None:
        """Reading a missing room's state is 404."""
        assert client.get("/api/v1/webxr/rooms/nope/state", headers=ALICE).status_code == 404

    def test_join_missing_404(self, client: TestClient) -> None:
        """Joining a missing room with the caller's own session is 404 ``Room not found``."""
        sid = self._session(client, ALICE)
        r = client.post("/api/v1/webxr/rooms/nope/join", json={"session_id": sid}, headers=ALICE)
        assert (r.status_code, r.json()["detail"]) == (404, "Room not found")

    def test_leave_missing_404(self, client: TestClient) -> None:
        """Leaving a missing room with the caller's own session is 404 ``Room not found``."""
        sid = self._session(client, ALICE)
        r = client.post("/api/v1/webxr/rooms/nope/leave", json={"session_id": sid}, headers=ALICE)
        assert (r.status_code, r.json()["detail"]) == (404, "Room not found")
