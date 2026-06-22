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
    def test_status(self, client: TestClient) -> None:
        body = client.get("/api/v3/localization/status").json()
        assert body["available"] is True
        assert body["phase"] == 30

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
