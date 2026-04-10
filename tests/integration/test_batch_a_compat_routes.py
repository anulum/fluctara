# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Batch A Compat Routes Tests
"""Integration tests for Batch A compat routes (voice, mobile-pwa, localization,
phase status aliases). Immersive has its own dedicated test file."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestVoiceCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/voice/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["intents"] > 0

    def test_parse(self, client: TestClient) -> None:
        r = client.post("/api/v3/voice/parse", json={"text": "start a session"})
        assert r.status_code == 200
        body = r.json()
        assert "intent" in body
        assert "command_id" in body
        assert 0.0 <= body["confidence"] <= 1.0

    def test_execute(self, client: TestClient) -> None:
        r = client.post("/api/v3/voice/execute", json={"text": "stop session"})
        assert r.status_code == 200
        body = r.json()
        assert body["executed"] is True

    def test_suggestions(self, client: TestClient) -> None:
        r = client.get("/api/v3/voice/suggestions")
        assert r.status_code == 200
        assert "suggestions" in r.json()

    def test_history(self, client: TestClient) -> None:
        r = client.get("/api/v3/voice/history")
        assert r.status_code == 200
        assert "history" in r.json()


class TestMobilePwaCompat:
    def test_manifest(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/manifest.json")
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "Fluctara — Audio Entrainment"
        assert body["display"] == "standalone"

    def test_service_worker(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/service-worker.js")
        assert r.status_code == 200
        assert "ServiceWorker".lower() in r.text.lower() or "addEventListener" in r.text

    def test_config(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/config")
        assert r.status_code == 200
        body = r.json()
        assert body["api_version"] == "v3"
        assert body["features"]["offline_mode"] is True

    def test_health(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "healthy"

    def test_register_device(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/mobile-pwa/register-device",
            json={"device_id": "test123", "platform": "ios", "push_token": "abc"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["push_token_registered"] is True

    def test_quick_session(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/quick-session")
        assert r.status_code == 200
        body = r.json()
        assert len(body["presets"]) >= 3


class TestLocalizationCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/status")
        assert r.status_code == 200
        assert r.json()["available"] is True

    def test_languages(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/languages")
        assert r.status_code == 200
        assert len(r.json()["languages"]) >= 5

    def test_translate(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/localization/translate",
            json={"key": "session.start", "language": "de"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["translation"] == "Sitzung starten"

    def test_translate_batch(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/localization/translate/batch",
            json={"keys": ["session.start", "session.stop"], "language": "sk"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["translations"]["session.start"] == "Spustiť reláciu"

    def test_translate_coverage(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/translate/coverage/de")
        assert r.status_code == 200
        assert r.json()["coverage_percent"] >= 0

    def test_cultural(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/cultural/CH")
        assert r.status_code == 200
        body = r.json()
        assert body["currency"] == "CHF"

    def test_cultural_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/cultural/XX")
        assert r.status_code == 404

    def test_accessibility_profile_create_get_update(self, client: TestClient) -> None:
        # create
        r = client.post(
            "/api/v3/localization/accessibility/profile",
            json={"user_id": "u1", "mode": "high_contrast", "preferences": {"font_size": "large"}},
        )
        assert r.status_code == 200
        # get
        r = client.get("/api/v3/localization/accessibility/profile/u1")
        assert r.status_code == 200
        body = r.json()
        assert body["mode"] == "high_contrast"
        assert body["color_scheme"] == "high_contrast"
        # update
        r = client.put(
            "/api/v3/localization/accessibility/profile/u1",
            json={"mode": "screen_reader"},
        )
        assert r.status_code == 200
        assert r.json()["mode"] == "screen_reader"

    def test_aria(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/accessibility/aria/play_button")
        assert r.status_code == 200
        assert r.json()["label"] == "Start session"

    def test_aria_with_value(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/accessibility/aria/volume_slider?value=75")
        assert r.status_code == 200
        assert "75" in r.json()["label"]

    def test_voice_guidance(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/voice-guidance/de/session_starting")
        assert r.status_code == 200
        assert "beginnt" in r.json()["text"]

    def test_narration(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/localization/voice-guidance/narration",
            json={"text": "Hello world", "language": "en"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "queued"

    def test_user_locale(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/localization/user-locale",
            json={"user_id": "u1", "locale": "sk", "region": "EU"},
        )
        assert r.status_code == 200
        assert r.json()["applied"] is True


class TestPhaseStatusAliases:
    def test_global_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/status")
        assert r.status_code == 200
        assert r.json()["available"] is True

    def test_phases_36_40(self, client: TestClient) -> None:
        r = client.get("/api/v3/phases-36-40/status")
        assert r.status_code == 200
        body = r.json()
        for phase in (
            "phase_36_clinical_protocols",
            "phase_37_ai_voice",
            "phase_38_immersive",
            "phase_39_advanced_sleep",
            "phase_40_clinical_expansion",
        ):
            assert phase in body
            assert body[phase]["available"] is True

    def test_phase6_aliases(self, client: TestClient) -> None:
        for sub in ("phase6a", "phase6b", "phase6c", "phase6d"):
            r = client.get(f"/api/v3/{sub}/status")
            assert r.status_code == 200
            assert r.json()["available"] is True

    def test_phase13_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/phase13/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert "Garmin" in body["features"]
