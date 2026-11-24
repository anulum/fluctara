# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 45 i18n & Accessibility Compat Routes Tests
"""Integration tests for the 29 /api/v3/i18n/* compat routes."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.i18ncompat as i18n_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    # Re-seed the catalogue + clear all per-user state.
    i18n_module._seed()


def _create_profile(
    client: TestClient,
    *,
    user_id: str = "alice",
    name: str = "Alice profile",
    extras: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"user_id": user_id, "name": name}
    if extras:
        payload.update(extras)
    r = client.post("/api/v3/i18n/accessibility/profiles", json=payload)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# -----------------------------------------------------------------------------
# Status & languages
# -----------------------------------------------------------------------------


class TestStatus:
    def test_status_counts_the_catalogue_and_the_callers_own_profiles(
        self, client: TestClient
    ) -> None:
        """Languages are catalogue data; the profile count is the caller's own."""
        body = client.get("/api/v3/i18n/status").json()
        assert body["status"] == "operational"
        assert body["languages"] == 8
        assert body["accessibility_profiles"] == 0
        assert body["wcag_audits"] == 0


class TestLanguages:
    def test_get_languages(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/languages").json()
        assert body["total"] == 8
        codes = {lang["code"] for lang in body["languages"]}
        assert {"en", "es", "fr", "de", "ar", "he", "zh-CN", "ja"}.issubset(codes)

    def test_get_language_existing(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/languages/en").json()
        assert body["code"] == "en"
        assert body["direction"] == "ltr"
        assert body["completion"]["completion_percent"] == 100.0

    def test_get_language_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/i18n/languages/xx")
        assert r.status_code == 404

    def test_get_rtl_languages(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/languages/rtl").json()
        codes = {lang["code"] for lang in body["rtl_languages"]}
        assert codes == {"ar", "he"}
        assert body["total"] == 2


# -----------------------------------------------------------------------------
# Translations
# -----------------------------------------------------------------------------


class TestTranslate:
    def test_translate_unknown_key_returns_key(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/i18n/translate", json={"key": "missing.key", "language": "en"}
        ).json()
        assert body["translation"] == "missing.key"

    def test_translate_known_key(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/translations",
            json={"key": "greeting", "language": "en", "value": "Hello"},
        )
        body = client.post(
            "/api/v3/i18n/translate", json={"key": "greeting", "language": "en"}
        ).json()
        assert body["translation"] == "Hello"

    def test_translate_with_variables(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/translations",
            json={"key": "welcome", "language": "en", "value": "Hi {name}"},
        )
        body = client.post(
            "/api/v3/i18n/translate",
            json={"key": "welcome", "language": "en", "variables": {"name": "Bob"}},
        ).json()
        assert body["translation"] == "Hi Bob"

    def test_translate_plural_one(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/translations",
            json={
                "key": "items",
                "language": "en",
                "value": "{count} items",
                "plural_forms": {"one": "{count} item", "other": "{count} items"},
            },
        )
        body = client.post(
            "/api/v3/i18n/translate",
            json={
                "key": "items",
                "language": "en",
                "variables": {"count": "1"},
                "count": 1,
            },
        ).json()
        assert body["translation"] == "1 item"

    def test_translate_plural_other(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/translations",
            json={
                "key": "items",
                "language": "en",
                "value": "{count} items",
                "plural_forms": {"one": "{count} item", "other": "{count} items"},
            },
        )
        body = client.post(
            "/api/v3/i18n/translate",
            json={
                "key": "items",
                "language": "en",
                "variables": {"count": "5"},
                "count": 5,
            },
        ).json()
        assert body["translation"] == "5 items"

    def test_translate_count_without_matching_form(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/translations",
            json={
                "key": "k",
                "language": "en",
                "value": "{count} default",
                "plural_forms": {"one": "{count} one"},
            },
        )
        body = client.post(
            "/api/v3/i18n/translate",
            json={
                "key": "k",
                "language": "en",
                "variables": {"count": "3"},
                "count": 3,
            },
        ).json()
        # No "other" form → falls back to template
        assert body["translation"] == "3 default"


class TestTranslateBatch:
    def test_batch_mixed(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/translations",
            json={"key": "greeting", "language": "en", "value": "Hello"},
        )
        body = client.post(
            "/api/v3/i18n/translate/batch",
            json={"keys": ["greeting", "missing"], "language": "en"},
        ).json()
        assert body["translations"]["greeting"] == "Hello"
        assert body["translations"]["missing"] == "missing"
        assert body["count"] == 2

    def test_batch_empty_keys_422(self, client: TestClient) -> None:
        r = client.post("/api/v3/i18n/translate/batch", json={"keys": [], "language": "en"})
        assert r.status_code == 422


class TestGetTranslations:
    def test_get_no_namespace(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/translations",
            json={"key": "a", "language": "en", "value": "A"},
        )
        body = client.get("/api/v3/i18n/translations/en").json()
        assert body["count"] == 1
        assert body["translations"]["a"] == "A"

    def test_get_filtered_by_namespace(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/translations",
            json={
                "key": "a",
                "language": "en",
                "value": "A",
                "context": "common",
            },
        )
        client.post(
            "/api/v3/i18n/translations",
            json={
                "key": "b",
                "language": "en",
                "value": "B",
                "context": "errors",
            },
        )
        body = client.get("/api/v3/i18n/translations/en", params={"namespace": "errors"}).json()
        assert body["count"] == 1
        assert "b" in body["translations"]


class TestAddTranslation:
    def test_add_success(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/i18n/translations",
            json={"key": "k", "language": "en", "value": "Value"},
        ).json()
        assert body["id"].startswith("tr_")
        assert body["language"] == "en"

    def test_add_unsupported_language_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/i18n/translations",
            json={"key": "k", "language": "xx", "value": "v"},
        )
        assert r.status_code == 400


class TestNamespaces:
    def test_get_namespaces(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/namespaces").json()
        assert body["total"] == 3
        ids = {ns["id"] for ns in body["namespaces"]}
        assert ids == {"common", "errors", "settings"}


class TestCompletionStats:
    def test_completion_stats_sorted(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/completion").json()
        percents = [s["completion_percent"] for s in body["languages"]]
        assert percents == sorted(percents, reverse=True)
        # English seeded at 100% counts as fully translated
        assert body["fully_translated"] == 1


# -----------------------------------------------------------------------------
# Accessibility profiles
# -----------------------------------------------------------------------------


class TestProfiles:
    def test_create_default(self, client: TestClient) -> None:
        body = _create_profile(client)
        assert body["id"].startswith("prof_")
        # The profile owner is the bearer-token user, not the body value.
        assert body["user_id"] == "test_user"

    def test_create_with_modes(self, client: TestClient) -> None:
        body = _create_profile(
            client,
            extras={
                "contrast_mode": "high",
                "color_blind_mode": "protanopia",
                "font_size_scale": 1.5,
                "reduced_motion": True,
                "screen_reader_optimized": True,
                "keyboard_only": True,
                "focus_highlight_color": "#ff0000",
                "custom_css": "body { color: red; }",
                "features": {"high_contrast": True},
            },
        )
        prof = client.get(f"/api/v3/i18n/accessibility/profiles/{body['id']}").json()
        assert prof["contrast_mode"] == "high"
        assert prof["color_blind_mode"] == "protanopia"
        assert prof["features"] == {"high_contrast": True}

    def test_create_with_default_modes_when_blank(self, client: TestClient) -> None:
        body = _create_profile(
            client,
            extras={"contrast_mode": None, "color_blind_mode": None},
        )
        prof = client.get(f"/api/v3/i18n/accessibility/profiles/{body['id']}").json()
        assert prof["contrast_mode"] == "normal"
        assert prof["color_blind_mode"] == "none"

    def test_create_invalid_contrast_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/i18n/accessibility/profiles",
            json={"user_id": "u", "name": "n", "contrast_mode": "BOGUS"},
        )
        assert r.status_code == 400

    def test_create_invalid_color_blind_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/i18n/accessibility/profiles",
            json={"user_id": "u", "name": "n", "color_blind_mode": "BOGUS"},
        )
        assert r.status_code == 400

    def test_get_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/i18n/accessibility/profiles/missing")
        assert r.status_code == 404

    def test_update_each_field(self, client: TestClient) -> None:
        prof = _create_profile(client)
        r = client.patch(
            f"/api/v3/i18n/accessibility/profiles/{prof['id']}",
            json={
                "name": "Renamed",
                "features": {"keyboard_navigation": True},
                "contrast_mode": "very_high",
                "color_blind_mode": "deuteranopia",
                "font_size_scale": 2.0,
                "reduced_motion": True,
                "screen_reader_optimized": True,
                "keyboard_only": True,
                "focus_highlight_color": "#00ff00",
                "custom_css": "div {}",
            },
        )
        assert r.status_code == 200
        body = client.get(f"/api/v3/i18n/accessibility/profiles/{prof['id']}").json()
        assert body["name"] == "Renamed"
        assert body["contrast_mode"] == "very_high"
        assert body["font_size_scale"] == 2.0

    def test_update_partial_no_fields(self, client: TestClient) -> None:
        prof = _create_profile(client)
        r = client.patch(f"/api/v3/i18n/accessibility/profiles/{prof['id']}", json={})
        assert r.status_code == 200
        # PATCH must enforce the same [0.5, 3.0] font_size_scale bounds as POST.
        too_small = client.patch(
            f"/api/v3/i18n/accessibility/profiles/{prof['id']}",
            json={"font_size_scale": 0.1},
        )
        too_large = client.patch(
            f"/api/v3/i18n/accessibility/profiles/{prof['id']}",
            json={"font_size_scale": 10.0},
        )
        assert too_small.status_code == 422
        assert too_large.status_code == 422

    def test_update_invalid_contrast_400(self, client: TestClient) -> None:
        prof = _create_profile(client)
        r = client.patch(
            f"/api/v3/i18n/accessibility/profiles/{prof['id']}",
            json={"contrast_mode": "BOGUS"},
        )
        assert r.status_code == 400

    def test_update_invalid_color_blind_400(self, client: TestClient) -> None:
        prof = _create_profile(client)
        r = client.patch(
            f"/api/v3/i18n/accessibility/profiles/{prof['id']}",
            json={"color_blind_mode": "BOGUS"},
        )
        assert r.status_code == 400

    def test_update_missing_404(self, client: TestClient) -> None:
        r = client.patch("/api/v3/i18n/accessibility/profiles/missing", json={"name": "x"})
        assert r.status_code == 404

    def test_get_css_default(self, client: TestClient) -> None:
        prof = _create_profile(client)
        body = client.get(f"/api/v3/i18n/accessibility/profiles/{prof['id']}/css").json()
        assert "font-size" in body["css"]

    def test_get_css_with_reduced_motion_and_custom(self, client: TestClient) -> None:
        prof = _create_profile(
            client,
            extras={"reduced_motion": True, "custom_css": "p { padding: 0; }"},
        )
        body = client.get(f"/api/v3/i18n/accessibility/profiles/{prof['id']}/css").json()
        assert "animation: none" in body["css"]
        assert "padding: 0" in body["css"]

    def test_get_css_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/i18n/accessibility/profiles/missing/css")
        assert r.status_code == 404


class TestAccessibilityCatalogues:
    def test_get_features(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/accessibility/features").json()
        assert body["total"] == 13
        ids = {f["id"] for f in body["features"]}
        assert "screen_reader" in ids

    def test_get_contrast_modes(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/accessibility/contrast-modes").json()
        ids = {m["id"] for m in body["modes"]}
        assert ids == {"normal", "high", "very_high", "inverted"}

    def test_get_color_blind_modes(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/accessibility/color-blind-modes").json()
        ids = {m["id"] for m in body["modes"]}
        assert ids == {
            "none",
            "protanopia",
            "deuteranopia",
            "tritanopia",
            "achromatopsia",
        }


# -----------------------------------------------------------------------------
# WCAG audits
# -----------------------------------------------------------------------------


class TestWCAGAudits:
    def test_running_an_audit_is_refused(self, client: TestClient) -> None:
        """No page is fetched or rendered, so no score is produced."""
        r = client.post(
            "/api/v3/i18n/accessibility/wcag/audit",
            json={"page_url": "https://example.com"},
        )
        assert r.status_code == 501
        assert "nothing here fetches or renders the page" in r.json()["detail"]

    def test_a_valid_level_is_still_required(self, client: TestClient) -> None:
        """The level is parsed before the refusal, so a wrong one is still a 400."""
        assert (
            client.post(
                "/api/v3/i18n/accessibility/wcag/audit",
                json={"page_url": "https://x.test", "level": "A"},
            ).status_code
            == 501
        )

    def test_run_audit_invalid_level_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/i18n/accessibility/wcag/audit",
            json={"page_url": "https://x", "level": "Z"},
        )
        assert r.status_code == 400

    def test_no_audit_can_be_read_because_none_is_stored(self, client: TestClient) -> None:
        """Nothing produces an audit, so every id is not found."""
        assert (
            client.get("/api/v3/i18n/accessibility/wcag/audits/audit_anything").status_code == 404
        )

    def test_get_audit_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/i18n/accessibility/wcag/audits/missing")
        assert r.status_code == 404

    def test_get_criteria_a(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/accessibility/wcag/criteria", params={"level": "A"}).json()
        assert body["total"] == 5

    def test_get_criteria_aa(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/accessibility/wcag/criteria", params={"level": "AA"}).json()
        assert body["total"] == 8

    def test_get_criteria_aaa(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/i18n/accessibility/wcag/criteria", params={"level": "AAA"}
        ).json()
        assert body["total"] == 10

    def test_get_criteria_invalid_400(self, client: TestClient) -> None:
        r = client.get("/api/v3/i18n/accessibility/wcag/criteria", params={"level": "Z"})
        assert r.status_code == 400


# -----------------------------------------------------------------------------
# ARIA configuration
# -----------------------------------------------------------------------------


class TestARIA:
    def test_set_and_get(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/accessibility/aria",
            json={
                "element_id": "btn1",
                "role": "button",
                "label": "Submit",
                "live": "polite",
                "expanded": True,
                "atomic": True,
                "hidden": False,
                "labelledby": "lbl1",
                "describedby": "desc1",
                "relevant": "additions",
                "haspopup": "menu",
                "controls": "menu1",
                "owns": "panel1",
            },
        )
        body = client.get("/api/v3/i18n/accessibility/aria/btn1").json()
        assert body["element_id"] == "btn1"
        assert body["html_attributes"]["aria-label"] == "Submit"
        assert body["html_attributes"]["aria-expanded"] == "true"
        assert body["html_attributes"]["aria-atomic"] == "true"

    def test_set_with_expanded_false(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/accessibility/aria",
            json={"element_id": "btn2", "role": "button", "expanded": False},
        )
        body = client.get("/api/v3/i18n/accessibility/aria/btn2").json()
        assert body["html_attributes"]["aria-expanded"] == "false"

    def test_set_with_hidden(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/accessibility/aria",
            json={"element_id": "btn3", "role": "button", "hidden": True},
        )
        body = client.get("/api/v3/i18n/accessibility/aria/btn3").json()
        assert body["html_attributes"]["aria-hidden"] == "true"

    def test_set_minimal(self, client: TestClient) -> None:
        client.post(
            "/api/v3/i18n/accessibility/aria",
            json={"element_id": "btn4", "role": "button"},
        )
        body = client.get("/api/v3/i18n/accessibility/aria/btn4").json()
        # No optional attrs → only role appears
        assert list(body["html_attributes"].keys()) == ["role"]

    def test_get_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/i18n/accessibility/aria/missing")
        assert r.status_code == 404


# -----------------------------------------------------------------------------
# Keyboard shortcuts
# -----------------------------------------------------------------------------


class TestShortcuts:
    def test_get_all(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/accessibility/shortcuts").json()
        assert body["total"] == 3
        assert "navigation" in body["by_category"]
        nav = body["by_category"]["navigation"][0]
        assert nav["key_combo"] == "Ctrl+K"

    def test_get_by_category(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/i18n/accessibility/shortcuts",
            params={"category": "general"},
        ).json()
        assert body["total"] == 1
        assert body["shortcuts"][0]["id"] == "toggle-help"

    def test_get_no_modifiers_combo(self, client: TestClient) -> None:
        # toggle-help has no modifiers; key_combo should equal the key.
        body = client.get(
            "/api/v3/i18n/accessibility/shortcuts",
            params={"category": "general"},
        ).json()
        assert body["shortcuts"][0]["key_combo"] == "?"

    def test_update_each_field(self, client: TestClient) -> None:
        r = client.patch(
            "/api/v3/i18n/accessibility/shortcuts/open-search",
            json={"key": "L", "modifiers": ["Alt"], "enabled": False},
        )
        assert r.status_code == 200
        body = client.get(
            "/api/v3/i18n/accessibility/shortcuts",
            params={"category": "navigation"},
        ).json()
        s = body["shortcuts"][0]
        assert s["key"] == "L"
        assert s["modifiers"] == ["Alt"]
        assert s["enabled"] is False

    def test_update_no_fields_noop(self, client: TestClient) -> None:
        r = client.patch("/api/v3/i18n/accessibility/shortcuts/open-search", json={})
        assert r.status_code == 200

    def test_update_missing_404(self, client: TestClient) -> None:
        r = client.patch(
            "/api/v3/i18n/accessibility/shortcuts/missing",
            json={"enabled": True},
        )
        assert r.status_code == 404

    def test_update_not_customizable_404(self, client: TestClient) -> None:
        r = client.patch(
            "/api/v3/i18n/accessibility/shortcuts/increase-font",
            json={"enabled": False},
        )
        assert r.status_code == 404


# -----------------------------------------------------------------------------
# User preferences
# -----------------------------------------------------------------------------


class TestUserPreferences:
    def test_set_and_get(self, client: TestClient) -> None:
        body = client.post(
            "/api/v3/i18n/preferences",
            json={
                "user_id": "alice",
                "language": "fr",
                "timezone": "Europe/Paris",
                "first_day_of_week": 1,
            },
        ).json()
        assert body["language"] == "fr"
        get_body = client.get("/api/v3/i18n/preferences/alice").json()
        assert get_body["language_name"] == "French"
        assert get_body["text_direction"] == "ltr"

    def test_set_unsupported_language_400(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/i18n/preferences",
            json={"user_id": "alice", "language": "xx"},
        )
        assert r.status_code == 400

    def test_get_missing_404(self, client: TestClient) -> None:
        r = client.get("/api/v3/i18n/preferences/ghost")
        assert r.status_code == 404

    def test_get_with_unknown_language_falls_back(self, client: TestClient) -> None:
        # Inject a prefs record (keyed by the token user) with a language that's
        # not in the catalogue to exercise the lang_config-None branch on read.
        i18n_module._user_prefs["test_user"] = {
            "user_id": "test_user",
            "language": "xx",
            "timezone": "UTC",
            "date_format": None,
            "time_format": None,
            "first_day_of_week": 0,
            "accessibility_profile_id": None,
            "created": "2026-01-01T00:00:00+00:00",
            "last_updated": "2026-01-01T00:00:00+00:00",
        }
        # The path id is ignored; the token user's own prefs are served.
        body = client.get("/api/v3/i18n/preferences/bob").json()
        assert body["language_name"] == "xx"
        assert body["text_direction"] == "ltr"


# -----------------------------------------------------------------------------
# Detect-language utility
# -----------------------------------------------------------------------------


class TestDetectLanguage:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("hello world", "en"),
            ("مرحبا", "ar"),
            ("שלום", "he"),
            ("привет", "ru"),
            ("안녕하세요", "ko"),
            ("สวัสดี", "th"),
            ("नमस्ते", "hi"),
        ],
    )
    def test_detect_known_blocks(self, client: TestClient, text: str, expected: str) -> None:
        body = client.get("/api/v3/i18n/detect-language", params={"text": text}).json()
        assert body["detected"] == expected

    def test_detect_japanese(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/detect-language", params={"text": "漢字とひらがな"}).json()
        assert body["detected"] == "ja"

    def test_detect_chinese(self, client: TestClient) -> None:
        body = client.get("/api/v3/i18n/detect-language", params={"text": "你好"}).json()
        assert body["detected"] == "zh-CN"

    def test_detect_empty_422(self, client: TestClient) -> None:
        r = client.get("/api/v3/i18n/detect-language", params={"text": ""})
        assert r.status_code == 422


# -----------------------------------------------------------------------------
# Format date / number
# -----------------------------------------------------------------------------


class TestFormatDate:
    def test_format_iso_date_en(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/i18n/format/date",
            params={"date": "2026-04-12T10:30:00Z", "language": "en"},
        ).json()
        assert body["formatted"] == "2026-04-12"

    def test_format_invalid_date_400(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/i18n/format/date",
            params={"date": "not-a-date", "language": "en"},
        )
        assert r.status_code == 400

    def test_format_unsupported_language_400(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/i18n/format/date",
            params={"date": "2026-04-12", "language": "xx"},
        )
        assert r.status_code == 400


class TestFormatNumber:
    def test_format_int_en(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 1234, "language": "en"},
        ).json()
        # English uses , for thousands and . for decimal; integer has no decimal
        assert body["formatted"] == "1,234"

    def test_format_decimal_en(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 1234.5, "language": "en"},
        ).json()
        assert body["formatted"] == "1,234.50"
        # Rounding across an integer boundary carries cleanly instead of dropping a unit.
        carried = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 999.999, "language": "en"},
        ).json()
        assert carried["formatted"] == "1,000.00"

    def test_format_decimal_de(self, client: TestClient) -> None:
        # German number_format pattern is "1.234,56" → dot thousands, comma decimal
        body = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 1234.5, "language": "de"},
        ).json()
        assert body["formatted"] == "1.234,50"

    def test_format_decimal_fr_space_thousands(self, client: TestClient) -> None:
        # French number_format pattern is "1 234,56" → space thousands
        body = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 1234.5, "language": "fr"},
        ).json()
        assert body["formatted"] == "1 234,50"

    def test_format_currency(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 1234, "language": "en", "currency": "true"},
        ).json()
        assert body["formatted"].startswith("£")
        assert body["currency_symbol"] == "£"

    @pytest.mark.parametrize("bad", ["inf", "-inf", "nan", "Infinity", "NaN"])
    def test_format_non_finite_number_is_400_not_500(self, client: TestClient, bad: str) -> None:
        # A plain float query accepts inf/nan; ``int(inf)`` raises OverflowError
        # and ``int(nan)`` raises ValueError, which used to surface as a 500.
        # A non-finite value must be rejected as a 400 before ``int(number)``.
        r = client.get(
            "/api/v3/i18n/format/number",
            params={"number": bad, "language": "en"},
        )
        assert r.status_code == 400
        body = r.json()
        assert isinstance(body, dict)
        assert body["detail"] == "number must be a finite value"

    def test_format_negative_number(self, client: TestClient) -> None:
        # A finite negative value stays a 200 (the guard rejects only non-finite).
        body = client.get(
            "/api/v3/i18n/format/number",
            params={"number": -1234.5, "language": "en"},
        ).json()
        assert body["formatted"] == "-1,234.50"
        # Negative fractions in (-1, 0) retain their minus sign; tiny negatives avoid "-0.00".
        neg_frac = client.get(
            "/api/v3/i18n/format/number",
            params={"number": -0.5, "language": "en"},
        ).json()
        assert neg_frac["formatted"] == "-0.50"
        tiny_neg = client.get(
            "/api/v3/i18n/format/number",
            params={"number": -0.001, "language": "en"},
        ).json()
        assert tiny_neg["formatted"] == "0.00"

    def test_format_unsupported_language_400(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 1, "language": "xx"},
        )
        assert r.status_code == 400

    def test_format_pattern_with_dot_first(self, client: TestClient) -> None:
        # Inject a custom language whose number_format pattern has dot before
        # comma to exercise the second branch of _separators_for_pattern.
        i18n_module._languages["zz"] = {
            **i18n_module._languages["en"],
            "code": "zz",
            "number_format": "1.234,56",
        }
        body = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 1234.5, "language": "zz"},
        ).json()
        assert body["formatted"] == "1.234,50"

    def test_format_pattern_no_separators(self, client: TestClient) -> None:
        # Inject a language whose number_format has neither , nor . nor space
        # to exercise the default-fallback branch.
        i18n_module._languages["yy"] = {
            **i18n_module._languages["en"],
            "code": "yy",
            "number_format": "plain",
        }
        body = client.get(
            "/api/v3/i18n/format/number",
            params={"number": 1234.5, "language": "yy"},
        ).json()
        assert body["formatted"] == "1,234.50"
