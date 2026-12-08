# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WebXR Suite
"""Tests for the WebXR/VR suite.

Covers the XR session lifecycle, the ten environment presets, the
visualisation catalogue, multi-user rooms with join/leave/state, hand,
eye and biometric tracking updates, spatial-audio ring generation, the
multi-user room workflow, and the create-session timing budget.

Spatial-audio placement is an eight-point trigonometric ring evaluated
once per session; there is no sample-rate compute kernel, so the engine
carries no Rust path.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from fluctara.webxr.suite import (
    ENVIRONMENT_PRESETS,
    WebXRSuite,
    WebXRValidationError,
    XRSession,
)
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


class TestWebXRSuite:
    def setup_method(self) -> Any:
        self.engine = WebXRSuite()

    def test_list_environments(self) -> None:
        envs = self.engine.list_environments()
        assert len(envs) == len(ENVIRONMENT_PRESETS)
        for env in envs:
            assert "id" in env

    def test_get_environment(self) -> None:
        env = self.engine.get_environment("void_meditation")
        assert env is not None
        assert env["id"] == "void_meditation"

    def test_get_environment_nonexistent(self) -> None:
        assert self.engine.get_environment("nonexistent") is None

    def test_list_visualizations(self) -> None:
        vis = self.engine.list_visualizations()
        assert "waveform" in vis
        assert "particles" in vis

    def test_create_session(self) -> None:
        s = self.engine.create_session()
        assert isinstance(s, XRSession)
        assert s.started_at != ""
        assert s.ended_at is None

    def test_create_session_with_config(self) -> None:
        cfg: dict[str, Any] = {
            "spatial_audio": True,
            "environment": "cosmic_journey",
            "nested": {"level": 1},
        }
        s = self.engine.create_session(cfg)
        assert len(s.audio_sources) > 0
        cfg["environment"] = "mutated"
        cfg["nested"]["level"] = 99
        fetched = must(self.engine.get_session(s.session_id))
        assert fetched["config"]["environment"] == "cosmic_journey"
        assert fetched["config"]["nested"]["level"] == 1

    def test_create_session_no_spatial_audio(self) -> None:
        s = self.engine.create_session({"spatial_audio": False})
        assert len(s.audio_sources) == 0

    def test_get_session(self) -> None:
        s = self.engine.create_session()
        fetched = self.engine.get_session(s.session_id)
        assert fetched is not None
        assert fetched["session_id"] == s.session_id

    def test_get_session_nonexistent(self) -> None:
        assert self.engine.get_session("no-id") is None

    def test_end_session(self) -> None:
        s = self.engine.create_session()
        ended = self.engine.end_session(s.session_id)
        assert ended is not None
        assert ended.ended_at is not None
        first_ended_at = ended.ended_at
        time.sleep(0.002)
        ended_again = self.engine.end_session(s.session_id)
        assert must(ended_again).ended_at == first_ended_at

    def test_end_session_nonexistent(self) -> None:
        assert self.engine.end_session("no-id") is None

    def test_end_session_removes_from_rooms(self) -> None:
        s = self.engine.create_session()
        room = self.engine.create_room("test")
        self.engine.join_room(room["room_id"], s.session_id)
        self.engine.end_session(s.session_id)
        state = self.engine.get_room_state(room["room_id"])
        assert s.session_id not in must(state)["users"]

    def test_list_sessions(self) -> None:
        self.engine.create_session()
        self.engine.create_session()
        sessions = self.engine.list_sessions()
        assert len(sessions) == 2

    def test_list_sessions_limit(self) -> None:
        for _ in range(5):
            self.engine.create_session()
        sessions = self.engine.list_sessions(limit=3)
        assert len(sessions) == 3
        assert self.engine.list_sessions(limit=0) == []
        assert self.engine.list_sessions(limit=-1) == []

    def test_create_room(self) -> None:
        room = self.engine.create_room("meditation")
        assert "room_id" in room
        assert room["name"] == "meditation"

    def test_join_room(self) -> None:
        room = self.engine.create_room("test")
        s = self.engine.create_session()
        result = self.engine.join_room(room["room_id"], s.session_id)
        assert result is not None
        assert s.session_id in result["users"]
        result["users"].append("injected")
        assert must(self.engine.get_room_state(room["room_id"]))["users"] == [s.session_id]

    def test_join_room_duplicate(self) -> None:
        room = self.engine.create_room("test")
        s = self.engine.create_session()
        self.engine.join_room(room["room_id"], s.session_id)
        result = self.engine.join_room(room["room_id"], s.session_id)
        assert must(result)["users"].count(s.session_id) == 1

    def test_join_room_nonexistent(self) -> None:
        assert self.engine.join_room("no-room", "sid") is None

    def test_leave_room(self) -> None:
        room = self.engine.create_room("test")
        s = self.engine.create_session()
        self.engine.join_room(room["room_id"], s.session_id)
        result = self.engine.leave_room(room["room_id"], s.session_id)
        assert s.session_id not in must(result)["users"]
        must(result)["users"].append("injected")
        assert must(self.engine.get_room_state(room["room_id"]))["users"] == []

    def test_leave_room_nonexistent(self) -> None:
        assert self.engine.leave_room("no-room", "sid") is None

    def test_leave_room_not_member(self) -> None:
        """A non-member leave preserves actual room members and the detached public room state."""
        room = self.engine.create_room("test")
        self.engine.join_room(room["room_id"], "present-user")
        before = self.engine.get_room_state(room["room_id"])
        result = self.engine.leave_room(room["room_id"], "not-in-room")
        assert result == {"room_id": room["room_id"], "users": ["present-user"]}
        assert self.engine.get_room_state(room["room_id"]) == before

    def test_get_room_state(self) -> None:
        room = self.engine.create_room("test")
        s = self.engine.create_session()
        self.engine.join_room(room["room_id"], s.session_id)
        state = self.engine.get_room_state(room["room_id"])
        assert state is not None
        assert s.session_id in state["users"]
        assert s.session_id in state["states"]

    def test_get_room_state_nonexistent(self) -> None:
        assert self.engine.get_room_state("no-room") is None

    def test_list_rooms(self) -> None:
        self.engine.create_room("a")
        self.engine.create_room("b")
        rooms = self.engine.list_rooms()
        assert len(rooms) == 2

    def test_update_hand_tracking(self) -> None:
        s = self.engine.create_session()
        payload = {"left": [0, 0, 0]}
        result = self.engine.update_hand_tracking(s.session_id, payload)
        assert result is not None
        assert result["hand_data"] == {"left": [0, 0, 0]}
        payload["left"].append(99)
        result["hand_data"]["left"].append(88)
        assert must(self.engine.get_session(s.session_id))["hand_data"] == {"left": [0, 0, 0]}

    def test_update_hand_tracking_nonexistent(self) -> None:
        assert self.engine.update_hand_tracking("no-id", {}) is None

    def test_update_eye_tracking(self) -> None:
        s = self.engine.create_session()
        payload = {"gaze": [0, 0, 1]}
        result = self.engine.update_eye_tracking(s.session_id, payload)
        assert result is not None
        payload["gaze"].append(99)
        result["eye_data"]["gaze"].append(88)
        assert must(self.engine.get_session(s.session_id))["eye_data"] == {"gaze": [0, 0, 1]}

    def test_update_eye_tracking_nonexistent(self) -> None:
        assert self.engine.update_eye_tracking("no-id", {}) is None

    def test_update_biometrics(self) -> None:
        s = self.engine.create_session()
        samples = [70]
        payload: dict[str, Any] = {"hr": 72, "samples": samples}
        result = self.engine.update_biometrics(s.session_id, payload)
        assert result is not None
        samples.append(999)
        result["biometrics"]["samples"].append(888)
        assert must(self.engine.get_session(s.session_id))["biometrics"] == {
            "hr": 72,
            "samples": [70],
        }

    def test_update_biometrics_nonexistent(self) -> None:
        assert self.engine.update_biometrics("no-id", {}) is None

    def test_get_audio_sources(self) -> None:
        s = self.engine.create_session()
        sources = self.engine.get_audio_sources(s.session_id)
        assert sources is not None
        assert len(sources) == 8
        sources[0]["gain"] = 99.0
        sources.clear()
        fresh = must(self.engine.get_audio_sources(s.session_id))
        assert len(fresh) == 8
        assert fresh[0]["gain"] == pytest.approx(0.125)

    def test_get_audio_sources_nonexistent(self) -> None:
        assert self.engine.get_audio_sources("no-id") is None

    def test_update_audio_source(self) -> None:
        s = self.engine.create_session()
        result = self.engine.update_audio_source(
            s.session_id,
            "src-0",
            {
                "gain": 0.5,
                "frequency_hz": 528.0,
                "active": False,
                "position": {"x": 1, "y": 2.5, "z": -1},
            },
        )
        assert result is not None
        assert result["gain"] == 0.5
        assert result["frequency_hz"] == 528.0
        assert result["active"] is False
        assert result["position"] == {"x": 1.0, "y": 2.5, "z": -1.0}
        result["gain"] = 999.0
        assert must(self.engine.get_audio_sources(s.session_id))[0]["gain"] == 0.5

        for bad_updates in (
            {"source_id": "hijacked"},
            {"unknown_field": 1},
            {"gain": True},
            {"gain": -0.1},
            {"gain": float("nan")},
            {"gain": "loud"},
            {"frequency_hz": False},
            {"frequency_hz": 0.0},
            {"frequency_hz": -10.0},
            {"frequency_hz": float("inf")},
            {"active": 1},
            {"active": "yes"},
            {"position": "origin"},
            {"position": {"w": 1.0}},
            {"position": {"x": True}},
            {"position": {"y": float("nan")}},
        ):
            with pytest.raises(WebXRValidationError):
                self.engine.update_audio_source(s.session_id, "src-0", bad_updates)

    def test_update_audio_source_nonexistent_session(self) -> None:
        assert self.engine.update_audio_source("no-id", "src-0", {}) is None

    def test_update_audio_source_nonexistent_source(self) -> None:
        s = self.engine.create_session()
        assert self.engine.update_audio_source(s.session_id, "nonexistent", {}) is None


class TestWebXRRoomWorkflow:
    """Two sessions sharing a room: join, observe state, leave, and end-cleanup."""

    def test_multi_user_room_join_state_leave_end(self) -> None:
        engine = WebXRSuite()
        a = engine.create_session()
        b = engine.create_session()
        room = engine.create_room("group")
        engine.join_room(room["room_id"], a.session_id)
        engine.join_room(room["room_id"], b.session_id)
        engine.update_biometrics(a.session_id, {"hr": 60})

        state = engine.get_room_state(room["room_id"])
        assert set(must(state)["users"]) == {a.session_id, b.session_id}
        assert must(state)["states"][a.session_id]["biometrics"] == {"hr": 60}
        must(state)["users"].append("ghost")
        must(state)["states"][a.session_id]["biometrics"]["hr"] = 999
        fresh_state = must(engine.get_room_state(room["room_id"]))
        assert set(fresh_state["users"]) == {a.session_id, b.session_id}
        assert fresh_state["states"][a.session_id]["biometrics"] == {"hr": 60}

        engine.leave_room(room["room_id"], b.session_id)
        assert must(engine.get_room_state(room["room_id"]))["users"] == [a.session_id]

        engine.end_session(a.session_id)
        assert a.session_id not in must(engine.get_room_state(room["room_id"]))["users"]

    def test_end_session_skips_rooms_without_member(self) -> None:
        engine = WebXRSuite()
        s = engine.create_session()
        room_with = engine.create_room("with")
        engine.create_room("without")
        engine.join_room(room_with["room_id"], s.session_id)
        # end_session walks every room; the one the session never joined
        # must be skipped without error.
        assert engine.end_session(s.session_id) is not None
        assert s.session_id not in must(engine.get_room_state(room_with["room_id"]))["users"]

    def test_get_room_state_skips_unknown_member(self) -> None:
        engine = WebXRSuite()
        room = engine.create_room("ghosts")
        # join_room records the id without requiring a live session; state
        # assembly must skip ids that resolve to no session.
        engine.join_room(room["room_id"], "ghost-sid")
        state = engine.get_room_state(room["room_id"])
        assert must(state)["users"] == ["ghost-sid"]
        assert must(state)["states"] == {}


class TestSpatialAudioGeneration:
    """The eight spatial sources sit on the unit circle with a rising harmonic series."""

    def test_spatial_sources_form_unit_ring(self) -> None:
        engine = WebXRSuite()
        s = engine.create_session({"spatial_audio": True})
        sources = must(engine.get_audio_sources(s.session_id))
        assert len(sources) == 8
        for i, src in enumerate(sources):
            assert src["source_id"] == f"src-{i}"
            assert src["gain"] == pytest.approx(0.125)
            radius = (src["position"]["x"] ** 2 + src["position"]["z"] ** 2) ** 0.5
            assert radius == pytest.approx(1.0, abs=1e-3)
            assert src["frequency_hz"] == pytest.approx(220.0 * (1 + i * 0.25))


class TestWebXRPerformance:
    """create_session generates the spatial ring each call; keep it cheap."""

    def test_create_session_budget(self) -> None:
        engine = WebXRSuite()
        start = time.perf_counter()
        for _ in range(3_000):
            engine.create_session({"spatial_audio": True})
        elapsed = time.perf_counter() - start
        # Generous ceiling so a shared CI runner's jitter does not flake; still
        # catches a real >2x regression into multi-second territory.
        assert elapsed < perf_budget(6.0), (
            f"create_session too slow: {elapsed:.3f}s for 3k sessions"
        )
