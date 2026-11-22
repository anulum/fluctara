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
default ``client`` fixture authenticates as ``alice``; ``_as("bob")`` mints a
second authenticated caller sharing the same process-local profile store.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.localizationcompat as loc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('alice', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    loc_module._PROFILES.clear()


class TestStatusAndCatalogue:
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
        body = client.get("/api/v3/localization/languages").json()
        assert any(item["code"] == "en" for item in body["languages"])

    def test_translate_fallback_to_key(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/localization/translate",
            json={"key": "definitely.missing", "language": "en"},
        ).json()
        assert body["translation"] == "definitely.missing"

    def test_translate_coverage_unknown_language_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/translate/coverage/zz")
        assert r.status_code == 404


class TestAccessibilityProfile:
    def test_create_profile_owned_by_token(self, client: TestClient) -> None:
        # A spoofed body user_id is ignored; the profile belongs to the token.
        body = client.post(
            "/api/v3/localization/accessibility/profile",
            json={"user_id": "victim", "mode": "high_contrast"},
        ).json()
        assert body["user_id"] == "alice"
        assert body["profile_id"] == "prof_alice"
        assert body["mode"] == "high_contrast"

    def test_get_profile_serves_token_user(self, client: TestClient) -> None:
        client.post(
            "/api/v3/localization/accessibility/profile",
            json={"mode": "screen_reader"},
        )
        # The path id is ignored; the token user's own profile is returned.
        body = client.get("/api/v3/localization/accessibility/profile/whoever").json()
        assert body["user_id"] == "alice"
        assert body["mode"] == "screen_reader"

    def test_get_profile_missing_404(self, client: TestClient) -> None:
        # The token user has no profile yet.
        r = client.get("/api/v3/localization/accessibility/profile/alice")
        assert r.status_code == 404

    def test_profile_isolated_by_token(self, client: TestClient) -> None:
        client.post(
            "/api/v3/localization/accessibility/profile",
            json={"mode": "high_contrast"},
        )
        # bob cannot read alice's profile by passing her id in the path.
        r = _as("bob").get("/api/v3/localization/accessibility/profile/alice")
        assert r.status_code == 404

    def test_update_profile_is_owner_only(self, client: TestClient) -> None:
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
        hijack = _as("bob").put(
            "/api/v3/localization/accessibility/profile/alice",
            json={"mode": "low_vision"},
        )
        assert hijack.status_code == 404
        assert client.get("/api/v3/localization/accessibility/profile/alice").json()["mode"] == (
            "dyslexia"
        )


class TestUserLocale:
    def test_set_locale_subject_is_token(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/localization/user-locale",
            json={"user_id": "victim", "locale": "en", "region": "EU"},
        ).json()
        assert body["user_id"] == "alice"
        assert body["locale"] == "en"

    def test_set_locale_unsupported_400(self, client: TestClient) -> None:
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
    def test_translate_batch(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/localization/translate/batch",
            json={"keys": ["session.start", "session.stop"], "language": "sk"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["translations"]["session.start"] == "Spustiť reláciu"

    def test_cultural(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/cultural/CH")
        assert r.status_code == 200
        body = r.json()
        assert body["currency"] == "CHF"

    def test_cultural_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/cultural/XX")
        assert r.status_code == 404


class TestLocalizationAccessibilityGuidance:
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


class TestLocalizationTranslateSuccess:
    def test_translate_found_key(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/localization/translate",
            json={"key": "session.start", "language": "de"},
        )
        assert r.status_code == 200
        assert r.json()["translation"] == "Sitzung starten"

    def test_translate_coverage_known_language(self, client: TestClient) -> None:
        r = client.get("/api/v3/localization/translate/coverage/de")
        assert r.status_code == 200
        assert r.json()["coverage_percent"] >= 0


class TestLocalizationProfileUpdate:
    def test_accessibility_profile_create_get_update(self, client: TestClient) -> None:
        # create (identity comes from the token, not the body/path)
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
