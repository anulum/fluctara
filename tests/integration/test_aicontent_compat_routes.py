# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Content Compat Routes Tests
"""Integration tests for the 8 /api/v5/ai-content/* standalone-compat routes."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from types import FrameType

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import fluctara.api.v1.aicontentcompat as ai_module
from fluctara.platform.auth import create_token
from fluctara.protocols.breath_patterns import PATTERNS as CITED_PATTERNS
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _biometric_choice_given(grant_biometrics: Callable[[str], None]) -> None:
    """Use a real account choice for generation, adaptation and feedback."""
    grant_biometrics("test_user")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    ai_module._content_store.clear()
    ai_module._active_sessions.clear()


class TestAIContentGenerate:
    def test_generate_basic(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "alice",
                "intent": "relaxation",
                "duration_minutes": 20,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "test_user"
        assert body["intent"] == "relaxation"
        assert len(body["segments"]) >= 2  # opening + closing at minimum
        assert body["method"] == "template_library"
        assert "not clinical criteria" in body["state_basis"]
        assert body["reported_state"] == "unknown"  # no biometrics
        assert "content_id" in body

    def test_generate_with_biometrics_stressed(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "bob",
                "intent": "stress_relief",
                "duration_minutes": 15,
                "biometric_context": {"stress_index": 85.0},
            },
        )
        assert r.status_code == 200
        assert r.json()["reported_state"] == "stressed"

    def test_generate_without_breathing(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "c",
                "intent": "focus",
                "duration_minutes": 30,
                "include_breathing": False,
                "include_visualization": True,
            },
        )
        body = r.json()
        assert body["breathing_guide"] is None
        assert body["visualization_prompts"] is not None
        # No breathing segment
        assert not any(s["type"] == "breathing" for s in body["segments"])

    def test_generate_without_visualization(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "c",
                "intent": "sleep",
                "duration_minutes": 45,
                "include_breathing": True,
                "include_visualization": False,
            },
        )
        body = r.json()
        assert body["visualization_prompts"] is None
        assert not any(s["type"] == "visualization" for s in body["segments"])

    @pytest.mark.parametrize(
        ("intent", "pattern_id", "spoken"),
        [
            ("relaxation", "coherence", "Breathe in for 5 s, breathe out for 5 s."),
            (
                "focus",
                "box",
                "Breathe in for 4 s, hold for 4 s, breathe out for 4 s, pause for 4 s.",
            ),
            ("sleep", "relaxation_478", "Breathe in for 4 s, hold for 7 s, breathe out for 8 s."),
            (
                "stress_relief",
                "physiological_sigh",
                "Breathe in for 1.5 s, breathe in again for 1.5 s, breathe out for 6 s.",
            ),
        ],
    )
    def test_breathing_follows_the_cited_pattern_of_its_intent(
        self, client: TestClient, intent: str, pattern_id: str, spoken: str
    ) -> None:
        """The segment says the cited phases in order; the guide counts whole cycles."""
        body = client.post(
            "/api/v5/ai-content/generate",
            json={"user_id": "b", "intent": intent, "duration_minutes": 10},
        ).json()
        cited = CITED_PATTERNS[pattern_id]
        (segment,) = [s for s in body["segments"] if s["type"] == "breathing"]
        assert segment["text"] == spoken
        assert segment["pattern"] == {
            "pattern_id": pattern_id,
            "name": cited.name,
            "phases": [[p.kind.value, p.seconds] for p in cited.phases],
            "citation": cited.citation,
            "timing_source": cited.timing_source.value,
        }
        guide = body["breathing_guide"]
        assert guide["pattern"] == segment["pattern"]
        assert guide["cycle_seconds"] == cited.cycle_seconds
        assert guide["total_cycles"] == int(600 / cited.cycle_seconds)

    def test_energy_has_no_cited_pattern_so_no_breathing(self, client: TestClient) -> None:
        """The former 3 s / 3 s energy breathing had no source; the intent now has none."""
        body = client.post(
            "/api/v5/ai-content/generate",
            json={"user_id": "e", "intent": "energy", "duration_minutes": 10},
        ).json()
        assert body["breathing_guide"] is None
        assert not any(s["type"] == "breathing" for s in body["segments"])

    def test_generate_intent_without_breathing_template(self, client: TestClient) -> None:
        """meditation lacks a breathing pattern — breathing guide should be None."""
        r = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "m",
                "intent": "meditation",
                "duration_minutes": 30,
                "include_breathing": True,
            },
        )
        body = r.json()
        assert body["breathing_guide"] is None

    def test_generate_intent_without_visualization_template(self, client: TestClient) -> None:
        """meditation lacks a visualization theme — prompts should be None."""
        r = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "m",
                "intent": "meditation",
                "duration_minutes": 30,
                "include_visualization": True,
            },
        )
        assert r.json()["visualization_prompts"] is None

    def test_generate_duration_validation(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "x",
                "intent": "focus",
                "duration_minutes": 999,
            },
        )
        assert r.status_code == 422


class TestAIContentBiometricStateDetection:
    """Every branch of the state-detection helper."""

    def _generate(self, client: TestClient, bio: dict[str, float]) -> str:
        r = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "u",
                "intent": "relaxation",
                "duration_minutes": 10,
                "biometric_context": bio,
            },
        )
        state: str = r.json()["reported_state"]
        return state

    def test_unknown_no_bio_context(self, client: TestClient) -> None:
        """No biometric_context field at all → 'unknown'."""
        r = client.post(
            "/api/v5/ai-content/generate",
            json={"user_id": "u", "intent": "relaxation", "duration_minutes": 10},
        )
        assert r.json()["reported_state"] == "unknown"

    def test_empty_bio_context_is_alert(self, client: TestClient) -> None:
        """Empty dict creates all-None BiometricContext → 'alert' (fallthrough)."""
        assert self._generate(client, {}) == "alert"

    def test_stressed(self, client: TestClient) -> None:
        assert self._generate(client, {"stress_index": 80.0}) == "stressed"

    def test_flow(self, client: TestClient) -> None:
        assert self._generate(client, {"coherence": 0.9}) == "flow"

    def test_anxious(self, client: TestClient) -> None:
        assert self._generate(client, {"hrv": 20.0}) == "anxious"

    def test_relaxed(self, client: TestClient) -> None:
        assert self._generate(client, {"eeg_alpha_power": 70.0}) == "relaxed"

    def test_drowsy(self, client: TestClient) -> None:
        assert self._generate(client, {"eeg_theta_power": 65.0}) == "drowsy"

    def test_focused(self, client: TestClient) -> None:
        assert self._generate(client, {"eeg_gamma_power": 55.0}) == "focused"

    def test_calm(self, client: TestClient) -> None:
        assert self._generate(client, {"relaxation_index": 65.0}) == "calm"

    def test_alert_fallthrough(self, client: TestClient) -> None:
        # Provide low-value biometrics that miss every upper-threshold
        assert (
            self._generate(
                client,
                {
                    "stress_index": 10.0,
                    "coherence": 0.3,
                    "hrv": 50.0,
                    "eeg_alpha_power": 10.0,
                    "eeg_theta_power": 10.0,
                    "eeg_gamma_power": 10.0,
                    "relaxation_index": 10.0,
                },
            )
            == "alert"
        )


class TestAIContentAdapt:
    def _seed_session(self, client: TestClient) -> str:
        gen = client.post(
            "/api/v5/ai-content/generate",
            json={
                "user_id": "alice",
                "intent": "relaxation",
                "duration_minutes": 20,
            },
        )
        content_id = gen.json()["content_id"]
        start = client.post(
            "/api/v5/ai-content/session/start",
            json={"content_id": content_id, "user_id": "alice"},
        )
        sid: str = start.json()["session_id"]
        return sid

    def test_adapt_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/adapt",
            json={
                "session_id": "nonexistent",
                "biometric_context": {},
                "current_segment": 0,
            },
        )
        assert r.status_code == 404

    def test_adapt_stress_detected(self, client: TestClient) -> None:
        sid = self._seed_session(client)
        r = client.post(
            "/api/v5/ai-content/adapt",
            json={
                "session_id": sid,
                "biometric_context": {"stress_index": 85.0},
                "current_segment": 0,
            },
        )
        body = r.json()
        assert body["recommendation"].startswith("Reported stress index above 60")
        assert body["applied"] is False
        assert body["audio_adjustment"]["action"] == "deepen_relaxation"
        assert body["next_segment_script"] is not None  # stressed state

    def test_adapt_high_coherence(self, client: TestClient) -> None:
        sid = self._seed_session(client)
        r = client.post(
            "/api/v5/ai-content/adapt",
            json={
                "session_id": sid,
                "biometric_context": {"coherence": 0.85},
                "current_segment": 0,
            },
        )
        body = r.json()
        # coherence 0.85 > 0.8 → flow state detected
        assert body["audio_adjustment"]["action"] == "maintain_flow"

    def test_adapt_fast_breath(self, client: TestClient) -> None:
        sid = self._seed_session(client)
        r = client.post(
            "/api/v5/ai-content/adapt",
            json={
                "session_id": sid,
                "biometric_context": {"breath_rate": 22.0},
                "current_segment": 0,
            },
        )
        body = r.json()
        assert body["breathing_adjustment"] is not None
        assert body["breathing_adjustment"]["extend_exhale"] is True

    def test_adapt_neutral_biometrics(self, client: TestClient) -> None:
        sid = self._seed_session(client)
        r = client.post(
            "/api/v5/ai-content/adapt",
            json={
                "session_id": sid,
                "biometric_context": {},
                "current_segment": 0,
            },
        )
        body = r.json()
        assert body["audio_adjustment"] is None
        assert body["breathing_adjustment"] is None
        assert body["next_segment_script"] is None

    def test_adapt_at_last_segment_no_next_script(self, client: TestClient) -> None:
        sid = self._seed_session(client)
        # Use a segment index past the end
        r = client.post(
            "/api/v5/ai-content/adapt",
            json={
                "session_id": sid,
                "biometric_context": {"stress_index": 90.0},
                "current_segment": 999,
            },
        )
        assert r.json()["next_segment_script"] is None


class TestAIContentDynamicMix:
    def test_mix_stressed(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/dynamic-mix",
            json={
                "user_id": "u",
                "intent": "relaxation",
                "biometric_context": {"stress_index": 80.0},
            },
        )
        body = r.json()
        assert body["reported_state"] == "stressed"
        assert body["layer_weights"]["nature"] == 0.4

    def test_mix_focused(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/dynamic-mix",
            json={
                "user_id": "u",
                "intent": "focus",
                "biometric_context": {"eeg_gamma_power": 55.0},
            },
        )
        body = r.json()
        assert body["layer_weights"]["binaural"] == 0.7

    def test_mix_drowsy_not_sleep(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/dynamic-mix",
            json={
                "user_id": "u",
                "intent": "energy",
                "biometric_context": {"eeg_theta_power": 70.0},
            },
        )
        body = r.json()
        assert body["recommended_binaural"] == 14.0  # Beta push
        assert body["layer_weights"]["isochronic"] == 0.5

    def test_mix_drowsy_sleep_intent_keeps_defaults(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/dynamic-mix",
            json={
                "user_id": "u",
                "intent": "sleep",
                "biometric_context": {"eeg_theta_power": 70.0},
            },
        )
        body = r.json()
        # Sleep + drowsy → no beta push
        assert body["recommended_binaural"] != 14.0

    def test_mix_high_coherence_reduces_volume(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/dynamic-mix",
            json={
                "user_id": "u",
                "intent": "meditation",
                "biometric_context": {"coherence": 0.75},
            },
        )
        assert r.json()["volume_adjustments"]["master"] == 0.9

    def test_mix_neutral(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/dynamic-mix",
            json={
                "user_id": "u",
                "intent": "creativity",
                "biometric_context": {},
            },
        )
        body = r.json()
        # Unknown state → default weights
        assert body["layer_weights"]["nature"] == 0.2


class TestAIContentContentLookup:
    def test_get_content_known(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v5/ai-content/generate",
            json={"user_id": "u", "intent": "focus", "duration_minutes": 10},
        )
        cid = gen.json()["content_id"]
        r = client.get(f"/api/v5/ai-content/content/{cid}")
        assert r.status_code == 200
        assert r.json()["content_id"] == cid

    def test_get_content_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v5/ai-content/content/nonexistent_id")
        assert r.status_code == 404


class TestAIContentSessionLifecycle:
    def test_start_unknown_content(self, client: TestClient) -> None:
        r = client.post(
            "/api/v5/ai-content/session/start",
            json={"content_id": "ghost", "user_id": "u"},
        )
        assert r.status_code == 404

    def test_start_and_complete_session(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        gen = client.post(
            "/api/v5/ai-content/generate",
            json={"user_id": "u", "intent": "focus", "duration_minutes": 10},
        )
        cid = gen.json()["content_id"]
        start = client.post(
            "/api/v5/ai-content/session/start",
            json={"content_id": cid, "user_id": "u"},
        )
        assert start.status_code == 200
        sid = start.json()["session_id"]
        assert start.json()["first_segment"]["type"] == "opening"

        complete = client.post(
            f"/api/v5/ai-content/session/{sid}/complete",
            json={"feedback": {"rating": 5}},
        )
        assert complete.status_code == 200
        assert complete.json()["feedback_received"] is True

        grant_biometrics("erase_alice")
        grant_biometrics("erase_bob")
        alice_headers = {"Authorization": f"Bearer {create_token('erase_alice', _AUTH_SECRET)}"}
        bob_headers = {"Authorization": f"Bearer {create_token('erase_bob', _AUTH_SECRET)}"}
        alice_bio_cid = client.post(
            "/api/v5/ai-content/generate",
            json={
                "intent": "stress_relief",
                "duration_minutes": 15,
                "biometric_context": {"stress_index": 85.0},
            },
            headers=alice_headers,
        ).json()["content_id"]
        alice_bio_sid = client.post(
            "/api/v5/ai-content/session/start",
            json={"content_id": alice_bio_cid},
            headers=alice_headers,
        ).json()["session_id"]
        alice_plain_cid = client.post(
            "/api/v5/ai-content/generate",
            json={"intent": "relaxation", "duration_minutes": 10},
            headers=alice_headers,
        ).json()["content_id"]
        alice_plain_sid = client.post(
            "/api/v5/ai-content/session/start",
            json={"content_id": alice_plain_cid},
            headers=alice_headers,
        ).json()["session_id"]
        bob_bio_cid = client.post(
            "/api/v5/ai-content/generate",
            json={
                "intent": "focus",
                "duration_minutes": 15,
                "biometric_context": {"stress_index": 85.0},
            },
            headers=bob_headers,
        ).json()["content_id"]
        bob_bio_sid = client.post(
            "/api/v5/ai-content/session/start",
            json={"content_id": bob_bio_cid},
            headers=bob_headers,
        ).json()["session_id"]

        with Session(create_engine("sqlite://")) as db:
            assert ai_module.forget_script_biometrics("erase_alice", db) == 2
            assert alice_bio_cid not in ai_module._content_store
            assert alice_bio_sid not in ai_module._active_sessions
            assert alice_plain_cid in ai_module._content_store
            assert alice_plain_sid in ai_module._active_sessions
            assert bob_bio_cid in ai_module._content_store
            assert bob_bio_sid in ai_module._active_sessions
            assert ai_module.forget_script_biometrics("erase_alice", db) == 0

        assert ai_module.erase_user_data("erase_alice") == 2
        assert alice_plain_cid not in ai_module._content_store
        assert alice_plain_sid not in ai_module._active_sessions
        assert bob_bio_cid in ai_module._content_store
        assert bob_bio_sid in ai_module._active_sessions
        assert ai_module.erase_user_data("erase_alice") == 0

    def test_complete_without_feedback_body(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v5/ai-content/generate",
            json={"user_id": "u", "intent": "focus", "duration_minutes": 10},
        )
        cid = gen.json()["content_id"]
        start = client.post(
            "/api/v5/ai-content/session/start",
            json={"content_id": cid, "user_id": "u"},
        )
        sid = start.json()["session_id"]
        r = client.post(f"/api/v5/ai-content/session/{sid}/complete")
        assert r.status_code == 200
        assert r.json()["feedback_received"] is False

    def test_complete_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v5/ai-content/session/nonexistent/complete")
        assert r.status_code == 404

    def test_complete_corrupted_started_at(self, client: TestClient) -> None:
        """Malformed started_at falls through to duration_minutes=0.0."""
        # Seed an active session with a corrupt timestamp
        ai_module._active_sessions["corrupt"] = {
            "content_id": "x",
            "content": {"segments": []},
            "user_id": "test_user",
            "started_at": "not-an-iso",
            "current_segment": 0,
            "adaptations_applied": [],
        }
        r = client.post("/api/v5/ai-content/session/corrupt/complete")
        assert r.status_code == 200
        assert r.json()["duration_minutes"] == 0.0


class TestAIContentStart_EmptySegments:
    def test_start_with_no_segments(self, client: TestClient) -> None:
        """first_segment falls back to None when content has no segments."""
        ai_module._content_store["empty_content"] = {
            "content_id": "empty_content",
            "user_id": "test_user",
            "segments": [],
            "audio_parameters": {"carrier": 100.0},
            "script": "",
        }
        r = client.post(
            "/api/v5/ai-content/session/start",
            json={"content_id": "empty_content", "user_id": "u"},
        )
        assert r.status_code == 200
        assert r.json()["first_segment"] is None


class TestAIContentCatalogues:
    def test_templates(self, client: TestClient) -> None:
        r = client.get("/api/v5/ai-content/templates")
        assert r.status_code == 200
        body = r.json()
        assert "relaxation" in body["intents"]
        assert "guided_meditation" in body["content_types"]
        assert body["duration_range"]["max"] == 120

    def test_state_mapping(self, client: TestClient) -> None:
        r = client.get("/api/v5/ai-content/state-mapping")
        assert r.status_code == 200
        body = r.json()
        assert "stressed" in body["states"]
        assert body["detection_criteria"]["stressed"] == "stress_index > 70"


class TestBounds:
    """Generated scripts, open sessions and caller-supplied maps are bounded."""

    def test_generated_scripts_are_bounded(self, client: TestClient) -> None:
        """Two writers compete for the last script while another account can still write."""
        owner = "bounded_ai_concurrent"
        token = create_token(owner, _AUTH_SECRET)
        body = {"intent": "relaxation", "duration_minutes": 20}
        request = ai_module.ContentGenerationRequest.model_validate(body)
        limit = ai_module.MAX_CONTENT
        for _ in range(limit - 1):
            ai_module.generate_content(request, user_id=owner)
        base = "/api/v5/ai-content"
        events: list[tuple[int, str, int]] = []

        def observe(frame: FrameType, event: str, arg: object) -> None:
            # Count actual scripts before counting and before releasing the lock.
            if frame.f_code is not ai_module.generate_content.__code__:
                return
            target = getattr(arg, "__self__", None)
            name = getattr(arg, "__name__", "")
            if target is ai_module._LOCK and (event, name) == ("c_return", "__enter__"):
                step = "acquired"
            elif target is ai_module._content_store and (event, name) == ("c_call", "values"):
                step = "count"
            elif target is ai_module._LOCK and (event, name) == ("c_call", "__exit__"):
                step = "releasing"
            else:
                return
            events.append((threading.get_ident(), step, len(ai_module._content_store)))

        barrier = threading.Barrier(2)

        def submit() -> tuple[int, str | None]:
            local = TestClient(client.app)
            local.headers["Authorization"] = f"Bearer {token}"
            barrier.wait(timeout=120)
            response = local.post(f"{base}/generate", json=body)
            return response.status_code, response.json().get("content_id")

        previous = threading.getprofile()
        # A request may run in a worker thread that an earlier request left waiting.
        threading.setprofile_all_threads(observe)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                writers = [pool.submit(submit) for _ in range(2)]
                results = sorted(writer.result(timeout=120) for writer in writers)
        finally:
            threading.setprofile_all_threads(previous)

        assert [status for status, _ in results] == [200, 409]
        # CPython may unwind the refusal without an explicit __exit__ event.
        assert ai_module._LOCK.acquire(timeout=120)
        ai_module._LOCK.release()
        steps = [(step, size) for _, step, size in events]
        expected = [
            ("acquired", limit - 1),
            ("count", limit - 1),
            ("releasing", limit),
            ("acquired", limit),
            ("count", limit),
        ]
        assert steps in (expected, expected + [("releasing", limit)])
        assert len({tid for tid, _, _ in events[:3]}) == 1
        assert len({tid for tid, _, _ in events[3:]}) == 1

        headers = {"Authorization": f"Bearer {token}"}
        winning = client.get(f"{base}/content/{results[0][1]}", headers=headers)
        assert winning.json()["user_id"] == owner
        assert client.post(f"{base}/generate", json=body, headers=headers).status_code == 409
        assert client.post(f"{base}/generate", json=body).status_code == 200

    def test_open_sessions_are_bounded(self, client: TestClient) -> None:
        """Completing one of twenty open sessions makes room for exactly one more."""
        base = "/api/v5/ai-content"
        content_id = client.post(
            f"{base}/generate", json={"intent": "focus", "duration_minutes": 20}
        ).json()["content_id"]
        start = {"content_id": content_id}
        endpoint = f"{base}/session/start"
        sessions = set()
        for _ in range(ai_module.MAX_SESSIONS):
            response = client.post(endpoint, json=start)
            assert response.status_code == 200, response.text
            sessions.add(response.json()["session_id"])
        assert len(sessions) == ai_module.MAX_SESSIONS
        assert client.post(endpoint, json=start).status_code == 409
        finished = client.post(f"{base}/session/{sessions.pop()}/complete")
        assert finished.status_code == 200, finished.text
        assert client.post(endpoint, json=start).status_code == 200
        assert client.post(endpoint, json=start).status_code == 409

    def test_preferences_are_flat_and_bounded(self, client: TestClient) -> None:
        """A nested preference map is refused before it is stored."""
        refused = client.post(
            "/api/v5/ai-content/generate",
            json={
                "intent": "relaxation",
                "duration_minutes": 20,
                "user_preferences": {"voice": {"name": "calm"}},
            },
        )
        assert refused.status_code == 422
