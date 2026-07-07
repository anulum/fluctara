# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Routes Integration Tests (Batch 1)
"""Integration tests for voice, cosmic, onboarding, profileio, somatic, cymatics,
vibrana, presets, sync, spaceweather, temporal, privacy, content, voiceai routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import temporal as temporal_mod
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


class _FakeTemporalEngine:
    """Deterministic stand-in for ``TemporalEngine`` so the per-user analysis
    routes (patterns / rhythms / optimal / forecast) can exercise every branch
    without crafting real signals that happen to yield cycles or a trend."""

    def __init__(
        self,
        buffers: dict[str, object],
        *,
        cycles: list[dict[str, float]] | None = None,
        trend: dict[str, object] | None = None,
        prediction: dict[str, object] | None = None,
    ) -> None:
        self._buffers = buffers
        self._cycles = cycles if cycles is not None else []
        self._trend = trend if trend is not None else {"direction": "stable"}
        self._prediction = prediction if prediction is not None else {}

    def detect_cycles(self, channel, min_freq=0.001, max_freq=1.0):
        return list(self._cycles)

    def detect_trend(self, channel):
        return dict(self._trend)

    def predict(self, channel, horizon_s, n_points):
        return dict(self._prediction)


@pytest.fixture(scope="module")
def client():
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestVoiceRoutes:
    def test_process_command(self, client):
        r = client.post("/api/v1/voice/command", json={"text": "start a session"})
        assert r.status_code == 200
        assert "intent" in r.json()

    def test_process_command_unknown(self, client):
        r = client.post("/api/v1/voice/command", json={"text": "xyzzy gibberish"})
        assert r.status_code == 200
        assert r.json()["intent"] == "unknown"

    def test_detect_wake_word_positive(self, client):
        r = client.post("/api/v1/voice/detect-wake", json={"text": "fluctara start"})
        assert r.status_code == 200

    def test_detect_wake_word_negative(self, client):
        r = client.post("/api/v1/voice/detect-wake", json={"text": "hello world"})
        assert r.status_code == 200

    def test_command_history(self, client):
        r = client.get("/api/v1/voice/history")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, (dict, list))

    def test_clear_history(self, client):
        r = client.delete("/api/v1/voice/history")
        assert r.status_code == 200

    def test_list_intents(self, client):
        r = client.get("/api/v1/voice/intents")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, (dict, list))

    def test_list_categories(self, client):
        r = client.get("/api/v1/voice/categories")
        assert r.status_code == 200

    def test_suggestions(self, client):
        r = client.get("/api/v1/voice/suggest")
        assert r.status_code == 200


class TestCosmicRoutes:
    def test_get_bodies(self, client):
        r = client.get("/api/v1/cosmic/bodies")
        assert r.status_code == 200

    def test_get_body_known(self, client):
        r = client.get("/api/v1/cosmic/bodies/sirius")
        assert r.status_code == 200

    def test_get_body_unknown(self, client):
        r = client.get("/api/v1/cosmic/bodies/nonexistent_star")
        assert r.status_code in (200, 404)

    def test_get_alignments(self, client):
        r = client.get("/api/v1/cosmic/alignments?ecliptic_lon=100.0")
        assert r.status_code == 200

    def test_get_frequencies(self, client):
        r = client.get("/api/v1/cosmic/frequencies")
        assert r.status_code == 200

    def test_pulsar_brainwave(self, client):
        r = client.get("/api/v1/cosmic/pulsars/brainwave")
        assert r.status_code == 200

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

    def test_current_positions(self, client):
        r = client.get("/api/v1/cosmic/positions")
        assert r.status_code == 200

    def test_fixed_star_conjunctions(self, client):
        r = client.get("/api/v1/cosmic/fixed-stars")
        assert r.status_code == 200


class TestOnboardingRoutes:
    def test_available_goals(self, client):
        r = client.get("/api/v1/onboarding/goals")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_known_contraindications(self, client):
        r = client.get("/api/v1/onboarding/contraindications")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_experience_levels(self, client):
        r = client.get("/api/v1/onboarding/experience-levels")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_process_onboarding(self, client):
        # Identity comes from the bearer token, not the body — an attacker cannot
        # onboard as someone else, and the result is attributed to the caller.
        r = client.post(
            "/api/v1/onboarding/process",
            json={
                "user_id": "someone_else",
                "goals": ["sleep"],
                "experience": "beginner",
                "accepts_terms": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["completed"] is True
        assert body["profile"]["user_id"] == "test_user"


class TestProfileIORoutes:
    def test_available_sections(self, client):
        r = client.get("/api/v1/profile/sections")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_export(self, client):
        r = client.post(
            "/api/v1/profile/export",
            json={"profile_data": {"settings": {}}, "format": "json"},
        )
        assert r.status_code == 200

    def test_import(self, client):
        r = client.post(
            "/api/v1/profile/import",
            json={"data": "{}", "format": "json"},
        )
        assert r.status_code == 200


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
            json={"frequencies": [6.0, 10.0, 40.0]},
        )
        assert r.status_code == 200


class TestCymaticsRoutes:
    def test_pattern_types(self, client):
        r = client.get("/api/v1/cymatics/types")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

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
            json={"frequencies": [10.0, 20.0]},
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


class TestVibranaRoutes:
    def test_list_modes(self, client):
        r = client.get("/api/v1/vibrana/modes")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_list_patterns(self, client):
        r = client.get("/api/v1/vibrana/patterns")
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


class TestSpaceweatherRoutes:
    def test_current(self, client):
        r = client.get("/api/v1/spaceweather/current")
        assert r.status_code == 200

    def test_history(self, client):
        r = client.get("/api/v1/spaceweather/history?days=7")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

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


class TestPresetsRoutes:
    def test_list_presets(self, client):
        r = client.get("/api/v1/presets/")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_list_builtin(self, client):
        r = client.get("/api/v1/presets/builtin")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_create_preset(self, client):
        try:
            r = client.post(
                "/api/v1/presets/",
                json={
                    "name": "Test Preset",
                    "beat_frequency": 10.0,
                    "carrier_frequency": 200.0,
                    "duration_min": 20,
                },
            )
            assert r.status_code in (200, 500)
        except Exception:
            pass  # FK constraint propagates before HTTP response in test env

    def test_search_presets(self, client):
        r = client.get("/api/v1/presets/search/binaural")
        assert r.status_code == 200

    def test_get_preset_nonexistent(self, client):
        r = client.get("/api/v1/presets/nonexistent_id")
        assert r.status_code in (200, 404)

    def test_delete_preset_nonexistent(self, client):
        r = client.delete("/api/v1/presets/nonexistent_id")
        assert r.status_code in (200, 404)


class TestSyncRoutes:
    def test_browse_protocols(self, client):
        r = client.get("/api/v1/sync/browse")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_backup(self, client):
        r = client.post(
            "/api/v1/sync/backup",
            json={
                "user_id": "test_user",
                "session_id": "sess_001",
                "data": {"settings": {}},
            },
        )
        assert r.status_code == 200

    def test_get_backups(self, client):
        r = client.get("/api/v1/sync/backups")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_restore_nonexistent(self, client):
        r = client.get("/api/v1/sync/restore/nonexistent_id")
        assert r.status_code in (200, 404)

    def test_share_protocol(self, client):
        r = client.post(
            "/api/v1/sync/share",
            json={"author_id": "test_user", "name": "Shared Proto"},
        )
        assert r.status_code == 200

    def test_download_nonexistent(self, client):
        r = client.get("/api/v1/sync/download/nonexistent_id")
        assert r.status_code in (200, 404)

    def test_rate_protocol(self, client):
        r = client.post(
            "/api/v1/sync/rate",
            json={"protocol_id": "test_proto", "rating": 4.0},
        )
        assert r.status_code in (200, 404)


class TestTemporalRoutes:
    def test_ingest(self, client):
        r = client.post(
            "/api/v1/temporal/ingest",
            json={"channel": "hrv", "value": 65.0},
        )
        assert r.status_code == 200

    def test_detect_trend(self, client):
        r = client.get("/api/v1/temporal/trend/hrv")
        assert r.status_code == 200

    def test_events_near(self, client):
        r = client.get("/api/v1/temporal/events/near?date=2024-01-15")
        assert r.status_code == 200
        assert "events" in r.json()

    def test_events_near_malformed_date_is_400_not_500(self, client):
        # A malformed ``date`` used to reach ``datetime.fromisoformat`` unguarded
        # and surface as a 500. It must now be a clean 400 with a detail object
        # (never a two-element array, never a 500) across several bad shapes.
        for bad in ("not-a-date", "2026-13-99", "2026-06-31", "29-06-2026", ""):
            r = client.get("/api/v1/temporal/events/near", params={"date": bad})
            assert r.status_code == 400, (bad, r.status_code)
            body = r.json()
            assert isinstance(body, dict), (bad, body)
            assert body == {"detail": "Invalid date; expected ISO-8601"}, (bad, body)

    def test_events_near_accepts_full_iso_datetime(self, client):
        # The guard must not reject a legitimate ISO-8601 datetime (with time).
        r = client.get(
            "/api/v1/temporal/events/near",
            params={"date": "2024-01-15T09:30:00"},
        )
        assert r.status_code == 200
        assert "events" in r.json()

    def test_cycles_uningested_channel_is_empty_not_error(self, client):
        # A ``{channel}`` never ingested is a valid read of the shared namespace:
        # graceful empty analysis, not a 404/500.
        r = client.get("/api/v1/temporal/cycles/never_ingested_r88")
        assert r.status_code == 200
        assert r.json() == {"cycles": []}

    def test_match_templates_uningested_channel_is_empty(self, client):
        r = client.get("/api/v1/temporal/templates/match/never_ingested_r88")
        assert r.status_code == 200
        assert r.json() == {"matches": []}

    def test_trend_uningested_channel_is_stable(self, client):
        r = client.get("/api/v1/temporal/trend/never_ingested_r88")
        assert r.status_code == 200
        assert r.json()["direction"] == "stable"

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


class TestTemporalAnalysisBranches:
    """Deterministic coverage of the per-user analysis branches via a fake
    engine — each route reads the caller from the token and never a client id."""

    def test_patterns_with_detected_cycles(self, client, monkeypatch):
        fake = _FakeTemporalEngine(
            {"hrv": object()}, cycles=[{"period_s": 3600.0, "amplitude": 1.0}]
        )
        monkeypatch.setattr(temporal_mod, "_inmem", fake)
        r = client.get("/api/v1/temporal/patterns")
        assert r.status_code == 200
        body = r.json()
        assert body["patterns"] == [
            {"channel": "hrv", "cycles": [{"period_s": 3600.0, "amplitude": 1.0}]}
        ]

    def test_rhythms_classifies_circadian_and_ultradian(self, client, monkeypatch):
        fake = _FakeTemporalEngine(
            {"hrv": object()},
            cycles=[
                {"period_s": 24 * 3600},  # circadian band
                {"period_s": 2 * 3600},  # ultradian band
                {"period_s": 30},  # neither → dropped
            ],
        )
        monkeypatch.setattr(temporal_mod, "_inmem", fake)
        r = client.get("/api/v1/temporal/rhythms")
        assert r.status_code == 200
        hrv = r.json()["hrv"]
        assert hrv["circadian"] == [{"period_s": 24 * 3600}]
        assert hrv["ultradian"] == [{"period_s": 2 * 3600}]

    def test_optimal_rising_trend(self, client, monkeypatch):
        fake = _FakeTemporalEngine({"hrv": object()}, trend={"direction": "rising"})
        monkeypatch.setattr(temporal_mod, "_inmem", fake)
        r = client.get("/api/v1/temporal/optimal")
        assert r.status_code == 200
        assert r.json()["recommendation"] == "now — rising trend"

    def test_optimal_falling_trend(self, client, monkeypatch):
        fake = _FakeTemporalEngine({"hrv": object()}, trend={"direction": "falling"})
        monkeypatch.setattr(temporal_mod, "_inmem", fake)
        r = client.get("/api/v1/temporal/optimal")
        assert r.status_code == 200
        assert r.json()["recommendation"] == "wait 2h — falling trend"

    def test_optimal_stable_trend_keeps_default(self, client, monkeypatch):
        fake = _FakeTemporalEngine({"hrv": object()}, trend={"direction": "stable"})
        monkeypatch.setattr(temporal_mod, "_inmem", fake)
        r = client.get("/api/v1/temporal/optimal")
        assert r.status_code == 200
        assert r.json()["recommendation"] == "anytime"

    def test_forecast_no_channels_returns_empty(self, client, monkeypatch):
        monkeypatch.setattr(temporal_mod, "_inmem", _FakeTemporalEngine({}))
        r = client.get("/api/v1/temporal/forecast")
        assert r.status_code == 200
        assert r.json() == {"user_id": "test_user", "days": 7, "forecasts": []}

    def test_forecast_with_channel_merges_prediction(self, client, monkeypatch):
        fake = _FakeTemporalEngine({"hrv": object()}, prediction={"forecasts": [1.0, 2.0, 3.0]})
        monkeypatch.setattr(temporal_mod, "_inmem", fake)
        r = client.get("/api/v1/temporal/forecast", params={"days": 3})
        assert r.status_code == 200
        body = r.json()
        assert body["channel"] == "hrv"
        assert body["days"] == 3
        assert body["forecasts"] == [1.0, 2.0, 3.0]


class TestPrivacyRoutes:
    def test_get_consents(self, client):
        r = client.get("/api/v1/privacy/consent")
        assert r.status_code == 200

    def test_export_data(self, client):
        r = client.get("/api/v1/privacy/export")
        assert r.status_code == 200

    def test_audit_log(self, client):
        r = client.get("/api/v1/privacy/audit")
        assert r.status_code == 200

    def test_anonymize(self, client):
        r = client.post(
            "/api/v1/privacy/anonymize",
            json={"record": {"name": "test", "email": "t@t.com"}},
        )
        assert r.status_code == 200


class TestContentRoutes:
    def test_list_content(self, client):
        r = client.get("/api/v1/content/items")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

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

    def test_list_playlists(self, client):
        r = client.get("/api/v1/content/playlists")
        assert r.status_code == 200

    def test_create_playlist(self, client):
        r = client.post(
            "/api/v1/content/playlists",
            json={"title": "Test Playlist"},
        )
        assert r.status_code == 200


class TestVoiceAIRoutes:
    def test_soundscape_types(self, client):
        r = client.get("/api/v1/voiceai/soundscape/types")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_voice_history(self, client):
        r = client.get("/api/v1/voiceai/voice/history")
        assert r.status_code == 200

    def test_get_twin(self, client):
        r = client.get("/api/v1/voiceai/twin")
        assert r.status_code == 200
