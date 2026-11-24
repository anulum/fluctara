# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — i18n / Accessibility Route Contract Tests
"""Route-level contract for i18n & accessibility at ``/api/v1/i18n``.

Real end-to-end tests against ``create_app()`` — no mocks, no fakes; every value
is pinned from the real ORM-backed :class:`I18nAccessibilitySuite` on an isolated
StaticPool database. The surface covers the language catalogue (list + by-code
success/404), translations (set, get with found / fallback / missing shapes,
batch, per-locale list), the per-user accessibility profile (set, read-when-set,
default-when-unset), the WCAG audit (run + list), the ARIA descriptor, the
colour-blind / contrast mode catalogues, the contrast-ratio computation, and the
anonymous auth contract. Restart survival is pinned in
``test_i18n_persistence.py``.

The ``GET /translations/{locale}/coverage`` route was historically shadowed by
``GET /translations/{locale}/{key}`` (registered earlier, matching
``key="coverage"``); the router now registers coverage static-before-dynamic,
so the handler is live — the coverage payload and the genuine-key lookup are
both pinned below.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/i18n"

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
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('i18n-user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _reset_engine() -> Iterator[None]:
    # Fresh i18n store per test so translations/profiles/audits do not leak.
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


class TestLanguages:
    def test_language_catalogue(self, client: TestClient) -> None:
        langs = client.get(f"{_BASE}/languages").json()["languages"]
        codes = {lang["code"] for lang in langs}
        assert {"en", "ar", "sk"} <= codes
        assert all({"code", "name", "native", "dir"} <= set(lang) for lang in langs)

    def test_get_language_success_and_missing(self, client: TestClient) -> None:
        ok = client.get(f"{_BASE}/languages/ar")
        assert ok.status_code == 200
        assert ok.json()["dir"] == "rtl"

        missing = client.get(f"{_BASE}/languages/zz")
        assert missing.status_code == 404


class TestTranslations:
    def test_set_then_get_translation(self, client: TestClient) -> None:
        created = client.post(
            f"{_BASE}/translations",
            json={"key": "hello", "locale": "en", "value": "Hello"},
        )
        assert created.status_code == 200
        assert created.json()["value"] == "Hello"

        fetched = client.get(f"{_BASE}/translations/en/hello")
        assert fetched.status_code == 200
        assert fetched.json()["value"] == "Hello"

    def test_missing_translation_is_flagged(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/translations/en/never-set")
        assert r.status_code == 200
        body = r.json()
        assert body["_missing"] is True
        assert body["value"] == "never-set"

    def test_fallback_translation_is_flagged(self, client: TestClient) -> None:
        client.post(
            f"{_BASE}/translations",
            json={"key": "greet", "locale": "en", "value": "Hi"},
        )
        r = client.get(f"{_BASE}/translations/es/greet?fallback=en")
        assert r.status_code == 200
        body = r.json()
        assert body["_fallback"] is True
        assert body["value"] == "Hi"

    def test_batch_get(self, client: TestClient) -> None:
        client.post(f"{_BASE}/translations", json={"key": "a", "locale": "en", "value": "A"})
        r = client.post(
            f"{_BASE}/translations/batch",
            json={"keys": ["a", "b"], "locale": "en"},
        )
        assert r.status_code == 200
        translations = r.json()["translations"]
        assert [t["key"] for t in translations] == ["a", "b"]
        assert translations[0]["value"] == "A"
        assert translations[1]["_missing"] is True

    def test_list_translations_for_locale(self, client: TestClient) -> None:
        client.post(f"{_BASE}/translations", json={"key": "k1", "locale": "de", "value": "1"})
        client.post(f"{_BASE}/translations", json={"key": "k2", "locale": "de", "value": "2"})
        r = client.get(f"{_BASE}/translations/de")
        assert r.status_code == 200
        assert {t["key"] for t in r.json()["translations"]} == {"k1", "k2"}

    def test_coverage_route_reaches_the_coverage_handler(self, client: TestClient) -> None:
        # Regression pin for the resolved shadow: /translations/{locale}/coverage
        # is registered BEFORE /translations/{locale}/{key}, so ".../coverage"
        # returns the coverage payload, not a get_translation lookup with
        # key="coverage".
        client.post(f"{_BASE}/translations", json={"key": "hello", "locale": "en", "value": "Hi"})
        client.post(f"{_BASE}/translations", json={"key": "hello", "locale": "sk", "value": "Ahoj"})
        r = client.get(f"{_BASE}/translations/sk/coverage")
        assert r.status_code == 200
        body = r.json()
        assert body["locale"] == "sk"
        assert body["total_keys"] == 1
        assert body["translated"] == 1
        assert body["coverage_pct"] == 100.0
        assert body["missing_keys"] == []

    def test_key_route_still_resolves_genuine_keys_after_the_reorder(
        self, client: TestClient
    ) -> None:
        client.post(f"{_BASE}/translations", json={"key": "greet2", "locale": "en", "value": "Yo"})
        r = client.get(f"{_BASE}/translations/en/greet2")
        assert r.status_code == 200
        assert r.json()["value"] == "Yo"


class TestAccessibilityProfile:
    def test_default_profile_when_unset(self, client: TestClient) -> None:
        # A fresh user has no stored profile — the route returns the default
        # accessibility profile rather than a 404.
        fresh = TestClient(create_app())
        fresh.headers["Authorization"] = f"Bearer {create_token('unset-user', _AUTH_SECRET)}"
        r = fresh.get(f"{_BASE}/profiles")
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "unset-user"
        assert body["profile_id"] == ""
        assert body["font_scale"] == 1.0

    def test_set_then_read_profile(self, client: TestClient) -> None:
        setter = client.post(
            f"{_BASE}/profiles",
            json={
                "settings": {
                    "high_contrast": True,
                    "font_scale": 1.5,
                    "color_blind_mode": "protanopia",
                    "contrast_mode": "enhanced",
                }
            },
        )
        assert setter.status_code == 200
        original_pid = setter.json()["profile_id"]
        assert setter.json()["high_contrast"] is True

        # Updating an existing profile must NEVER overwrite immutable identity fields.
        hijack = client.post(
            f"{_BASE}/profiles",
            json={
                "settings": {
                    "user_id": "victim-user",
                    "profile_id": "hijacked-id",
                    "reduced_motion": True,
                }
            },
        )
        assert hijack.status_code == 200
        assert hijack.json()["user_id"] == "i18n-user"
        assert hijack.json()["profile_id"] == original_pid
        assert hijack.json()["reduced_motion"] is True

        # Invalid field types / enum values / font scales must be rejected with HTTP 400.
        for bad_settings, expected in [
            ({"high_contrast": "yes"}, "Invalid boolean profile setting"),
            ({"color_blind_mode": "infrared"}, "Invalid color_blind_mode"),
            ({"contrast_mode": "blinding"}, "Invalid contrast_mode"),
            ({"font_scale": True}, "Invalid font_scale"),
            ({"font_scale": "big"}, "Invalid font_scale"),
            ({"font_scale": 0.0}, "Invalid font_scale"),
            ({"font_scale": 10.0}, "Invalid font_scale"),
        ]:
            bad = client.post(f"{_BASE}/profiles", json={"settings": bad_settings})
            assert bad.status_code == 400
            assert bad.json()["detail"] == expected

        stored = client.get(f"{_BASE}/profiles")
        assert stored.status_code == 200
        body = stored.json()
        assert body["high_contrast"] is True
        assert body["font_scale"] == 1.5
        assert body["profile_id"] == original_pid
        assert body["user_id"] == "i18n-user"


class TestAudit:
    def test_run_then_list_audit(self, client: TestClient) -> None:
        run = client.post(f"{_BASE}/audit", json={"target_level": "AA"})
        assert run.status_code == 200
        body = run.json()
        assert body["target_level"] == "AA"
        assert 0.0 <= body["score"] <= 100.0
        assert isinstance(body["violations"], list)

        aaa = client.post(f"{_BASE}/audit", json={"target_level": "AAA"})
        assert aaa.status_code == 200
        assert aaa.json()["target_level"] == "AAA"
        aaa_repeat = client.post(f"{_BASE}/audit", json={"target_level": "AAA"})
        assert aaa.json()["score"] == aaa_repeat.json()["score"]

        bad_level = client.post(f"{_BASE}/audit", json={"target_level": "AAAA"})
        assert bad_level.status_code == 400
        assert bad_level.json()["detail"] == "Invalid WCAG target level"

        assert client.get(f"{_BASE}/audits?limit=0").status_code == 422

        audits = client.get(f"{_BASE}/audits").json()["audits"]
        assert len(audits) == 3
        assert audits[0]["audit_id"] == body["audit_id"]


class TestAccessibilityDescriptors:
    def test_aria_config(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/aria")
        assert r.status_code == 200
        assert r.json()["live_regions"] is True

    def test_color_blind_modes(self, client: TestClient) -> None:
        modes = client.get(f"{_BASE}/color-blind-modes").json()["modes"]
        names = {m["mode"] for m in modes}
        assert {"none", "protanopia", "deuteranopia", "tritanopia", "achromat"} == names

    def test_contrast_modes(self, client: TestClient) -> None:
        modes = client.get(f"{_BASE}/contrast-modes").json()["modes"]
        assert {m["mode"] for m in modes} == {"normal", "enhanced", "high_contrast"}

    def test_contrast_check_black_on_white_is_maximal(self, client: TestClient) -> None:
        r = client.post(
            f"{_BASE}/contrast-check",
            json={"foreground": "#000000", "background": "#ffffff"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["ratio"] == 21.0
        assert body["passes_aa"] is True
        assert body["passes_aaa"] is True

        # Non-hex 6-character string must degrade to black luminance instead of HTTP 500.
        malformed = client.post(
            f"{_BASE}/contrast-check",
            json={"foreground": "#GGGGGG", "background": "#ffffff"},
        )
        assert malformed.status_code == 200
        assert malformed.json()["ratio"] == 21.0


class TestUnauthenticated:
    def test_routes_require_a_token(self) -> None:
        anon = TestClient(create_app())
        assert anon.get(f"{_BASE}/languages").status_code == 401
        assert anon.get(f"{_BASE}/profiles").status_code == 401
