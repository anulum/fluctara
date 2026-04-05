# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Routes Integration Tests (Batch 1)
"""Integration tests for voice, cosmic, onboarding, profileio, somatic, cymatics,
vibrana, presets, sync, spaceweather API routes.

Multi-angle: happy path + error path + edge cases per endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client():
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


# ======================================================================
# VOICE — /api/v1/voice
# ======================================================================


class TestVoiceRoutes:
    def test_process_command(self, client):
        r = client.post("/api/v1/voice/command", json={"text": "start a session"})
        assert r.status_code == 200
        data = r.json()
        assert "intent" in data
        assert "response" in data

    def test_process_command_unknown(self, client):
        r = client.post("/api/v1/voice/command", json={"text": "xyzzy gibberish"})
        assert r.status_code == 200
        assert r.json()["intent"] == "unknown"

    def test_detect_wake_word_positive(self, client):
        r = client.post("/api/v1/voice/detect-wake", json={"text": "fluctara start"})
        assert r.status_code == 200
        assert r.json()["detected"] is True

    def test_detect_wake_word_negative(self, client):
        r = client.post("/api/v1/voice/detect-wake", json={"text": "hello world"})
        assert r.status_code == 200
        assert r.json()["detected"] is False

    def test_command_history_empty(self, client):
        r = client.get("/api/v1/voice/history")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_clear_history(self, client):
        r = client.delete("/api/v1/voice/history")
        assert r.status_code == 200

    def test_list_intents(self, client):
        r = client.get("/api/v1/voice/intents")
        assert r.status_code == 200
        assert isinstance(r.json(), list)
        assert len(r.json()) > 0

    def test_list_categories(self, client):
        r = client.get("/api/v1/voice/categories")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_suggestions(self, client):
        r = client.get("/api/v1/voice/suggest")
        assert r.status_code == 200
        assert isinstance(r.json(), list)
        assert len(r.json()) > 0


# ======================================================================
# COSMIC — /api/v1/cosmic
# ======================================================================


class TestCosmicRoutes:
    def test_get_bodies(self, client):
        r = client.get("/api/v1/cosmic/bodies")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, dict)
        assert "sirius" in data or len(data) > 0

    def test_get_body_known(self, client):
        r = client.get("/api/v1/cosmic/bodies/sirius")
        assert r.status_code == 200

    def test_get_body_unknown(self, client):
        r = client.get("/api/v1/cosmic/bodies/nonexistent_star")
        assert r.status_code in (200, 404)

    def test_get_alignments(self, client):
        r = client.get("/api/v1/cosmic/alignments?longitude=100.0")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_get_frequencies(self, client):
        r = client.get("/api/v1/cosmic/frequencies")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_pulsar_brainwave(self, client):
        r = client.get("/api/v1/cosmic/pulsars/brainwave")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_calculate_chart(self, client):
        r = client.post(
            "/api/v1/cosmic/chart",
            json={
                "year": 1990,
                "month": 6,
                "day": 15,
                "hour": 12,
                "latitude": 47.0,
                "longitude": 8.0,
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert "planets" in data or "positions" in data or "ascendant" in data

    def test_current_positions(self, client):
        r = client.get("/api/v1/cosmic/positions")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_fixed_star_conjunctions(self, client):
        r = client.get("/api/v1/cosmic/fixed-stars")
        assert r.status_code == 200


# ======================================================================
# ONBOARDING — /api/v1/onboarding
# ======================================================================


class TestOnboardingRoutes:
    def test_available_goals(self, client):
        r = client.get("/api/v1/onboarding/goals")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_known_contraindications(self, client):
        r = client.get("/api/v1/onboarding/contraindications")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_experience_levels(self, client):
        r = client.get("/api/v1/onboarding/experience-levels")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_process_onboarding(self, client):
        r = client.post(
            "/api/v1/onboarding/process",
            json={
                "goals": ["sleep"],
                "experience_level": "beginner",
                "conditions": [],
            },
        )
        assert r.status_code == 200


# ======================================================================
# PROFILEIO — /api/v1/profile
# ======================================================================


class TestProfileIORoutes:
    def test_available_sections(self, client):
        r = client.get("/api/v1/profile/sections")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_export(self, client):
        r = client.post(
            "/api/v1/profile/export",
            json={"sections": ["settings"], "format": "json"},
        )
        assert r.status_code == 200

    def test_import(self, client):
        r = client.post(
            "/api/v1/profile/import",
            json={"data": {}, "format": "json"},
        )
        assert r.status_code == 200


# ======================================================================
# SOMATIC — /api/v1/somatic
# ======================================================================


class TestSomaticRoutes:
    def test_somatic_status(self, client):
        r = client.get("/api/v1/somatic/status")
        assert r.status_code == 200

    def test_generate_haptic_pattern(self, client):
        r = client.post(
            "/api/v1/somatic/pattern",
            json={"frequency": 10.0, "duration_ms": 500, "intensity": 0.8},
        )
        assert r.status_code == 200

    def test_node_mapping(self, client):
        r = client.post(
            "/api/v1/somatic/mapping",
            json={"body_region": "chest", "frequency": 6.0},
        )
        assert r.status_code == 200


# ======================================================================
# CYMATICS — /api/v1/cymatics
# ======================================================================


class TestCymaticsRoutes:
    def test_pattern_types(self, client):
        r = client.get("/api/v1/cymatics/types")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_chladni(self, client):
        r = client.post(
            "/api/v1/cymatics/chladni",
            json={"frequency": 440.0, "resolution": 64},
        )
        assert r.status_code == 200

    def test_faraday(self, client):
        r = client.post(
            "/api/v1/cymatics/faraday",
            json={"frequency": 100.0, "amplitude": 0.5},
        )
        assert r.status_code == 200

    def test_lissajous(self, client):
        r = client.post(
            "/api/v1/cymatics/lissajous",
            json={"freq_x": 3.0, "freq_y": 2.0, "phase": 1.57},
        )
        assert r.status_code == 200

    def test_oscilloscope(self, client):
        r = client.post(
            "/api/v1/cymatics/oscilloscope",
            json={"frequency": 10.0, "sample_rate": 256},
        )
        assert r.status_code == 200

    def test_spectrum(self, client):
        r = client.post(
            "/api/v1/cymatics/spectrum",
            json={"signal": [0.1, 0.5, 0.3, 0.7, 0.2, 0.6, 0.4, 0.8] * 32},
        )
        assert r.status_code == 200

    def test_scpn_pattern(self, client):
        r = client.get("/api/v1/cymatics/scpn/1")
        assert r.status_code == 200


# ======================================================================
# VIBRANA — /api/v1/vibrana
# ======================================================================


class TestVibranaRoutes:
    def test_list_modes(self, client):
        r = client.get("/api/v1/vibrana/modes")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_list_patterns(self, client):
        r = client.get("/api/v1/vibrana/patterns")
        assert r.status_code == 200

    def test_configure(self, client):
        r = client.post(
            "/api/v1/vibrana/configure",
            json={"mode": "flower_of_life", "frequency": 10.0},
        )
        assert r.status_code == 200

    def test_start_session(self, client):
        r = client.post("/api/v1/vibrana/session/start")
        assert r.status_code == 200

    def test_stop_session(self, client):
        r = client.post("/api/v1/vibrana/session/stop")
        assert r.status_code == 200

    def test_get_geometry(self, client):
        r = client.get("/api/v1/vibrana/geometry")
        assert r.status_code == 200

    def test_get_state(self, client):
        r = client.get("/api/v1/vibrana/state")
        assert r.status_code == 200

    def test_sync_entrainment(self, client):
        r = client.post(
            "/api/v1/vibrana/sync",
            json={"frequency": 10.0, "evs_score": 0.7},
        )
        assert r.status_code == 200


# ======================================================================
# SPACEWEATHER — /api/v1/spaceweather
# ======================================================================


class TestSpaceweatherRoutes:
    def test_current(self, client):
        r = client.get("/api/v1/spaceweather/current")
        assert r.status_code == 200

    def test_history(self, client):
        r = client.get("/api/v1/spaceweather/history?days=7")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_correlations(self, client):
        r = client.get("/api/v1/spaceweather/correlations")
        assert r.status_code == 200

    def test_recommendations(self, client):
        r = client.get("/api/v1/spaceweather/recommendations")
        assert r.status_code == 200

    def test_evaluate_alerts(self, client):
        r = client.post("/api/v1/spaceweather/alerts/evaluate")
        assert r.status_code == 200

    def test_hrv_correlation(self, client):
        r = client.get("/api/v1/spaceweather/alerts/hrv-correlation")
        assert r.status_code == 200


# ======================================================================
# PRESETS — /api/v1/presets
# ======================================================================


class TestPresetsRoutes:
    def test_list_presets(self, client):
        r = client.get("/api/v1/presets/")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_list_builtin(self, client):
        r = client.get("/api/v1/presets/builtin")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_create_preset(self, client):
        r = client.post(
            "/api/v1/presets/",
            json={"name": "Test Preset", "protocol_type": "binaural", "parameters": {"freq": 10.0}},
        )
        assert r.status_code == 200
        assert "preset_id" in r.json() or "id" in r.json() or r.json().get("name") == "Test Preset"

    def test_search_presets(self, client):
        r = client.get("/api/v1/presets/search/binaural")
        assert r.status_code == 200

    def test_get_preset_nonexistent(self, client):
        r = client.get("/api/v1/presets/nonexistent_id")
        assert r.status_code in (200, 404)

    def test_delete_preset_nonexistent(self, client):
        r = client.delete("/api/v1/presets/nonexistent_id")
        assert r.status_code in (200, 404)


# ======================================================================
# SYNC — /api/v1/sync
# ======================================================================


class TestSyncRoutes:
    def test_browse_protocols(self, client):
        r = client.get("/api/v1/sync/browse")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_backup(self, client):
        r = client.post(
            "/api/v1/sync/backup",
            json={"data": {"settings": {}}, "label": "test_backup"},
        )
        assert r.status_code == 200

    def test_get_backups(self, client):
        r = client.get("/api/v1/sync/backups")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_restore_nonexistent(self, client):
        r = client.get("/api/v1/sync/restore/nonexistent_id")
        assert r.status_code in (200, 404)

    def test_share_protocol(self, client):
        r = client.post(
            "/api/v1/sync/share",
            json={"protocol_id": "test_proto", "name": "Shared Proto", "data": {}},
        )
        assert r.status_code == 200

    def test_download_nonexistent(self, client):
        r = client.get("/api/v1/sync/download/nonexistent_id")
        assert r.status_code in (200, 404)

    def test_rate_protocol(self, client):
        r = client.post(
            "/api/v1/sync/rate",
            json={"protocol_id": "test_proto", "rating": 4},
        )
        assert r.status_code == 200


# ======================================================================
# TEMPORAL — /api/v1/temporal
# ======================================================================


class TestTemporalRoutes:
    def test_ingest(self, client):
        r = client.post(
            "/api/v1/temporal/ingest",
            json={"channel": "hrv", "value": 65.0},
        )
        assert r.status_code == 200

    def test_ingest_batch(self, client):
        r = client.post(
            "/api/v1/temporal/ingest/batch",
            json=[
                {"channel": "hrv", "value": 60.0},
                {"channel": "hrv", "value": 62.0},
                {"channel": "hrv", "value": 58.0},
            ],
        )
        assert r.status_code == 200

    def test_detect_cycles_insufficient_data(self, client):
        r = client.get("/api/v1/temporal/cycles/hrv")
        assert r.status_code == 200

    def test_detect_trend(self, client):
        r = client.get("/api/v1/temporal/trend/hrv")
        assert r.status_code == 200

    def test_events_near(self, client):
        r = client.get("/api/v1/temporal/events/near?date=2024-01-15")
        assert r.status_code == 200

    def test_patterns(self, client):
        r = client.get("/api/v1/temporal/patterns")
        assert r.status_code == 200

    def test_rhythms(self, client):
        r = client.get("/api/v1/temporal/rhythms")
        assert r.status_code == 200

    def test_optimal(self, client):
        r = client.get("/api/v1/temporal/optimal")
        assert r.status_code == 200

    def test_forecast(self, client):
        r = client.get("/api/v1/temporal/forecast")
        assert r.status_code == 200


# ======================================================================
# PRIVACY — /api/v1/privacy
# ======================================================================


class TestPrivacyRoutes:
    def test_record_consent(self, client):
        r = client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "biometrics", "granted": True},
        )
        assert r.status_code == 200

    def test_get_consents(self, client):
        r = client.get("/api/v1/privacy/consent")
        assert r.status_code == 200

    def test_withdraw_consent(self, client):
        r = client.post("/api/v1/privacy/consent/withdraw/biometrics")
        assert r.status_code == 200

    def test_export_data(self, client):
        r = client.get("/api/v1/privacy/export")
        assert r.status_code == 200

    def test_audit_log(self, client):
        r = client.get("/api/v1/privacy/audit")
        assert r.status_code == 200

    def test_delete_data(self, client):
        r = client.delete("/api/v1/privacy/data")
        assert r.status_code == 200

    def test_anonymize(self, client):
        r = client.post(
            "/api/v1/privacy/anonymize",
            json={"scope": "analytics"},
        )
        assert r.status_code == 200


# ======================================================================
# CONTENT — /api/v1/content
# ======================================================================


class TestContentRoutes:
    def test_list_content(self, client):
        r = client.get("/api/v1/content/items")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_get_categories(self, client):
        r = client.get("/api/v1/content/categories")
        assert r.status_code == 200

    def test_get_featured(self, client):
        r = client.get("/api/v1/content/featured")
        assert r.status_code == 200

    def test_get_content_nonexistent(self, client):
        r = client.get("/api/v1/content/items/nonexistent_id")
        assert r.status_code in (200, 404)

    def test_get_history(self, client):
        r = client.get("/api/v1/content/history")
        assert r.status_code == 200

    def test_get_favorites(self, client):
        r = client.get("/api/v1/content/favorites")
        assert r.status_code == 200

    def test_get_recommendations(self, client):
        r = client.get("/api/v1/content/recommendations")
        assert r.status_code == 200

    def test_list_playlists(self, client):
        r = client.get("/api/v1/content/playlists")
        assert r.status_code == 200

    def test_create_playlist(self, client):
        r = client.post(
            "/api/v1/content/playlists",
            json={"name": "Test Playlist", "description": "Test"},
        )
        assert r.status_code == 200


# ======================================================================
# VOICEAI — /api/v1/voiceai
# ======================================================================


class TestVoiceAIRoutes:
    def test_soundscape_types(self, client):
        r = client.get("/api/v1/voiceai/soundscape/types")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_voice_history(self, client):
        r = client.get("/api/v1/voiceai/voice/history")
        assert r.status_code == 200

    def test_get_twin(self, client):
        r = client.get("/api/v1/voiceai/twin")
        assert r.status_code == 200

    def test_update_twin(self, client):
        r = client.post(
            "/api/v1/voiceai/twin",
            json={"mood": 7, "energy": 6, "stress": 3},
        )
        assert r.status_code == 200
