# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Localization Compat Routes Tests
"""Integration tests for the /api/v3/localization/* compat routes.

Identity is taken from the bearer token: the accessibility-profile owner and the
user-locale subject come from the token, never the request body or path. The
default ``client`` fixture authenticates as ``alice``; ``_as(app, "bob")`` mints a
second authenticated caller sharing the same process-local profile store.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.localizationcompat as loc_module
from fluctara.platform.auth import create_token, get_auth_secret


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    """Authenticate Alice on the session application."""
    return _as(app, "alice")


def _as(app: FastAPI, user_id: str) -> TestClient:
    """Create a separate HTTP client with its own account identity."""
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, get_auth_secret())}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
    """Isolate the two accounts and restore any pre-existing profiles after the test."""
    accounts = ("alice", "bob")
    with loc_module._PROFILES_LOCK:
        saved = {
            key: loc_module._PROFILES.pop(key) for key in accounts if key in loc_module._PROFILES
        }
    try:
        yield
    finally:
        with loc_module._PROFILES_LOCK:
            for key in accounts:
                loc_module._PROFILES.pop(key, None)
            loc_module._PROFILES.update(saved)


class TestStatusAndCatalogue:
    """Check the language catalogue and account-specific profile indicator."""

    def test_status_reports_the_catalogue_and_the_callers_own_profile(
        self, client: TestClient
    ) -> None:
        """``profiles_active`` counted every account's profile; the caller sees its own."""
        body = client.get("/api/v3/localization/status").json()
        assert body["available"] is True
        assert body["languages"] > 0
        assert body["profile_set"] is False
        assert "profiles_active" not in body

    def test_languages(self, client: TestClient) -> None:
        """List English among the supported locale codes."""
        body = client.get("/api/v3/localization/languages").json()
        assert any(item["code"] == "en" for item in body["languages"])

    def test_translate_fallback_to_key(self, client: TestClient) -> None:
        """Echo an unknown key when no fallback was supplied."""
        body = client.post(
            "/api/v3/localization/translate",
            json={"key": "definitely.missing", "language": "en"},
        ).json()
        assert body["translation"] == "definitely.missing"

    def test_translate_coverage_unknown_language_404(self, client: TestClient) -> None:
        """Return 404 for coverage of an unsupported language."""
        r = client.get("/api/v3/localization/translate/coverage/zz")
        assert r.status_code == 404


class TestAccessibilityProfile:
    """Check profile ownership, partial updates and validation."""

    def test_create_profile_owned_by_token(self, client: TestClient) -> None:
        """Assign a new profile to the caller regardless of the submitted user ID."""
        body = client.post(
            "/api/v3/localization/accessibility/profile",
            json={"user_id": "victim", "mode": "high_contrast"},
        ).json()
        assert body["user_id"] == "alice"
        assert body["profile_id"] == "prof_alice"
        assert body["mode"] == "high_contrast"

    def test_get_profile_serves_token_user(self, client: TestClient) -> None:
        """Read the authenticated profile regardless of the path ID."""
        client.post(
            "/api/v3/localization/accessibility/profile",
            json={"mode": "screen_reader"},
        )
        # The path id is ignored; the token user's own profile is returned.
        body = client.get("/api/v3/localization/accessibility/profile/whoever").json()
        assert body["user_id"] == "alice"
        assert body["mode"] == "screen_reader"

    def test_get_profile_missing_404(self, client: TestClient) -> None:
        """Return 404 until the caller creates a profile."""
        r = client.get("/api/v3/localization/accessibility/profile/alice")
        assert r.status_code == 404

    def test_profile_isolated_by_token(self, app: FastAPI, client: TestClient) -> None:
        """Keep Alice's profile out of Bob's account."""
        client.post(
            "/api/v3/localization/accessibility/profile",
            json={"mode": "high_contrast"},
        )
        # bob cannot read alice's profile by passing her id in the path.
        r = _as(app, "bob").get("/api/v3/localization/accessibility/profile/alice")
        assert r.status_code == 404

    def test_update_profile_is_owner_only(self, app: FastAPI, client: TestClient) -> None:
        """Update only the caller's profile when the path names another account."""
        client.post(
            "/api/v3/localization/accessibility/profile",
            json={"mode": "standard"},
        )
        ok = client.put(
            "/api/v3/localization/accessibility/profile/alice",
            json={"mode": "dyslexia", "preferences": {"font": "open-dyslexic"}},
        )
        assert ok.status_code == 200
        assert ok.json()["mode"] == "dyslexia"
        # bob editing alice's path edits only his own (absent) profile → 404.
        hijack = _as(app, "bob").put(
            "/api/v3/localization/accessibility/profile/alice",
            json={"mode": "low_vision"},
        )
        assert hijack.status_code == 404
        assert client.get("/api/v3/localization/accessibility/profile/alice").json()["mode"] == (
            "dyslexia"
        )

    @pytest.mark.parametrize(
        "updates",
        [
            {"mode": "unknown", "preferences": {"zoom": 2}},
            {"mode": None},
            {"mode": "screen_reader", "preferences": None},
            {"preferences": [["zoom", 2]]},
        ],
    )
    def test_invalid_update_preserves_profile(
        self, client: TestClient, updates: dict[str, object]
    ) -> None:
        """Reject the entire update before either the mode or preferences can change."""
        url = "/api/v3/localization/accessibility/profile"
        original = {"mode": "high_contrast", "preferences": {"zoom": 1, "speech": True}}
        assert client.post(url, json=original).status_code == 200
        before = client.get(url + "/me").json()
        assert before["preferences"] == original["preferences"]
        assert client.put(url + "/me", json=updates).status_code == 422
        assert client.get(url + "/me").json() == before

    def test_partial_settings_survive_mode_changes(self, client: TestClient) -> None:
        """Keep unrelated preferences and allow an explicit return to standard mode."""
        url = "/api/v3/localization/accessibility/profile"
        original = {"mode": "low_vision", "preferences": {"zoom": 2, "speech": True}}
        assert client.post(url, json=original).status_code == 200
        response = client.put(url + "/me", json={"preferences": {"speech": False}})
        assert response.json() == {"success": True, "mode": "low_vision"}
        assert client.put(url + "/me", json={"mode": "standard"}).status_code == 200
        assert client.put(url + "/me", json={}).json() == {"success": True, "mode": "standard"}
        profile = client.get(url + "/me").json()
        assert profile["preferences"] == {"zoom": 2, "speech": False}
        assert profile["mode"] == "standard"


class TestUserLocale:
    """Check locale acknowledgement and language selection."""

    def test_set_locale_subject_is_token(self, client: TestClient) -> None:
        """Bind the locale receipt to the authenticated caller."""
        body = client.post(
            "/api/v3/localization/user-locale",
            json={"user_id": "victim", "locale": "en", "region": "EU"},
        ).json()
        assert body["user_id"] == "alice"
        assert body["locale"] == "en"

    def test_set_locale_unsupported_400(self, client: TestClient) -> None:
        """Reject an unsupported locale code."""
        r = client.post(
            "/api/v3/localization/user-locale",
            json={"locale": "zz"},
        )
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# batch translation, cultural profiles, ARIA labels, voice guidance & narration
# Relocated from the dissolved test_batch_a_compat_routes.py bucket — the only
# cover of these localizationcompat handlers (translate/batch, cultural/{region},
# accessibility/aria/{key}, voice-guidance/{lang}/{key}, voice-guidance/narration).
# ---------------------------------------------------------------------------


class TestLocalizationTranslateBatchAndCultural:
    """Check multilingual batches and regional settings."""

    def test_translate_batch(self, client: TestClient) -> None:
        """Translate session controls into Slovak in one request."""
        r = client.post(
            "/api/v3/localization/translate/batch",
            json={"keys": ["session.start", "session.stop"], "language": "sk"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["translations"]["session.start"] == "Spustiť reláciu"

    def test_cultural(self, client: TestClient) -> None:
        """Return Swiss currency conventions for the CH region."""
        r = client.get("/api/v3/localization/cultural/CH")
        assert r.status_code == 200
        body = r.json()
        assert body["currency"] == "CHF"

    def test_cultural_unknown(self, client: TestClient) -> None:
        """Reject an unknown region."""
        r = client.get("/api/v3/localization/cultural/XX")
        assert r.status_code == 404


class TestLocalizationAccessibilityGuidance:
    """Check control labels, guidance text and narration receipts."""

    def test_aria(self, client: TestClient) -> None:
        """Label the play control in English."""
        r = client.get("/api/v3/localization/accessibility/aria/play_button")
        assert r.status_code == 200
        assert r.json()["label"] == "Start session"

    def test_aria_with_value(self, client: TestClient) -> None:
        """Include the slider value in the volume label."""
        r = client.get("/api/v3/localization/accessibility/aria/volume_slider?value=75")
        assert r.status_code == 200
        assert "75" in r.json()["label"]

    def test_voice_guidance(self, client: TestClient) -> None:
        """Select the German session start phrase."""
        r = client.get("/api/v3/localization/voice-guidance/de/session_starting")
        assert r.status_code == 200
        assert "beginnt" in r.json()["text"]

    def test_narration(self, client: TestClient) -> None:
        """Return a queued narration acknowledgement."""
        r = client.post(
            "/api/v3/localization/voice-guidance/narration",
            json={"text": "Hello world", "language": "en"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "queued"


class TestLocalizationTranslateSuccess:
    """Check single-key translations and catalogue coverage."""

    def test_translate_found_key(self, client: TestClient) -> None:
        """Resolve the German start command."""
        r = client.post(
            "/api/v3/localization/translate",
            json={"key": "session.start", "language": "de"},
        )
        assert r.status_code == 200
        assert r.json()["translation"] == "Sitzung starten"

    def test_translate_coverage_known_language(self, client: TestClient) -> None:
        """Report coverage for a language with its own table."""
        r = client.get("/api/v3/localization/translate/coverage/de")
        assert r.status_code == 200
        assert r.json()["coverage_percent"] >= 0

    def test_english_fallback_does_not_inflate_coverage(self, client: TestClient) -> None:
        """Distinguish a supported locale from a translated catalogue."""
        url = "/api/v3/localization/translate"
        body = client.post(url, json={"key": "session.start", "language": "fr"}).json()
        assert body == {"key": "session.start", "language": "fr", "translation": "Start session"}
        coverage = client.get(url + "/coverage/fr").json()
        assert coverage["covered"] == 0
        assert coverage["coverage_percent"] == 0
        assert coverage["total_keys"] > 0


class TestLocalizationProfileUpdate:
    """Exercise successive changes to one profile."""

    def test_accessibility_profile_create_get_update(self, client: TestClient) -> None:
        """Read the contrast scheme and update mode and preferences independently."""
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
        # update (mode-only — exercises the no-preferences branch)
        r = client.put(
            "/api/v3/localization/accessibility/profile/u1",
            json={"mode": "screen_reader"},
        )
        assert r.status_code == 200
        assert r.json()["mode"] == "screen_reader"
        # update (preferences-only — exercises the no-mode branch)
        r = client.put(
            "/api/v3/localization/accessibility/profile/u1",
            json={"preferences": {"font_size": "x-large"}},
        )
        assert r.status_code == 200


def test_translate_substitutes_plain_keys_and_blocks_format_string_injection(
    client: TestClient,
) -> None:
    """Plain keys substitute; missing keys, attribute traversal, width specs and braces stay raw."""
    ok = client.post(
        "/api/v3/localization/translate",
        json={"key": "custom.greeting", "fallback": "Hello {name}", "params": {"name": "world"}},
    )
    assert ok.status_code == 200
    assert ok.json()["translation"] == "Hello world"

    missing = client.post(
        "/api/v3/localization/translate",
        json={"key": "custom.missing", "fallback": "Hello {missing}", "params": {"other": "1"}},
    )
    assert missing.status_code == 200
    assert missing.json()["translation"] == "Hello {missing}"

    for unsafe in ("{a.__class__.__mro__}", "{a:1000000}", "{unclosed"):
        resp = client.post(
            "/api/v3/localization/translate",
            json={"key": "custom.unsafe", "fallback": unsafe, "params": {"a": "x"}},
        )
        assert resp.status_code == 200
        assert resp.json()["translation"] == unsafe


def test_aria_timer_missing_element_and_missing_voice_guidance(client: TestClient) -> None:
    """Timer ARIA formats minutes/seconds; unknown ARIA elements and guidance keys return 404."""
    timer = client.get(
        "/api/v3/localization/accessibility/aria/session_timer",
        params={"minutes": 5, "seconds": 30},
    )
    assert timer.status_code == 200
    assert timer.json()["label"] == "Session time: 5 minutes 30 seconds"

    assert client.get("/api/v3/localization/accessibility/aria/unknown_element").status_code == 404
    assert client.get("/api/v3/localization/voice-guidance/en/unknown_guidance").status_code == 404
