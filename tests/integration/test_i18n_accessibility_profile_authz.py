# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — i18n Accessibility-Profile Owner-Scoping Tests
"""Cross-tenant authorisation for the by-id accessibility-profile surface (R85,
R66 second pass).

`api/v1/i18ncompat.py` stamps the caller's `user_id` on an accessibility profile
at create time, but the three by-id routes resolved on the `profile_id` alone:

  * `GET /accessibility/profiles/{profile_id}` — a foreign token read another
    user's full profile (owner id, name, custom CSS, focus colour).
  * `PATCH /accessibility/profiles/{profile_id}` — no auth dependency at all, so a
    foreign token could rename/re-theme another user's profile (tamper).
  * `GET /accessibility/profiles/{profile_id}/css` — a foreign token read the
    generated CSS, leaking the profile's custom_css / focus colour.

A foreign id must now be indistinguishable from a missing one (404, no existence
oracle); the owner keeps full read/update; anonymous callers get 401.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import cast

import pytest
from starlette.testclient import TestClient

import fluctara.api.v1.i18ncompat as i18ncompat
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}

_BASE = "/api/v3/i18n/accessibility/profiles"


@pytest.fixture(scope="module")
def api() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def _reset_profiles() -> Iterator[None]:
    """Isolate the process-global in-memory profile store per test."""
    i18ncompat._profiles.clear()
    yield
    i18ncompat._profiles.clear()


def _create(api: TestClient, headers: dict[str, str], **overrides: object) -> str:
    payload: dict[str, object] = {
        "name": "Owner profile",
        "custom_css": "body::after{content:'OWNER-SECRET'}",
        "focus_highlight_color": "#abcdef",
        "reduced_motion": True,
    }
    payload.update(overrides)
    r = api.post(_BASE, headers=headers, json=payload)
    assert r.status_code == 200, r.text
    return cast("str", r.json()["id"])


class TestAccessibilityProfileAuthz:
    def test_foreign_get_is_404(self, api: TestClient) -> None:
        pid = _create(api, _ALICE)
        r = api.get(f"{_BASE}/{pid}", headers=_BOB)
        assert r.status_code == 404
        # A foreign id folds into the same body a missing one returns (no oracle).
        assert r.json() == api.get(f"{_BASE}/does-not-exist", headers=_BOB).json()

    def test_foreign_patch_is_404_and_no_tamper(self, api: TestClient) -> None:
        pid = _create(api, _ALICE, name="Alice original")
        r = api.patch(f"{_BASE}/{pid}", headers=_BOB, json={"name": "BOB-HIJACKED"})
        assert r.status_code == 404
        owner_view = api.get(f"{_BASE}/{pid}", headers=_ALICE)
        assert owner_view.status_code == 200
        assert owner_view.json()["name"] == "Alice original"

    def test_foreign_css_is_404(self, api: TestClient) -> None:
        pid = _create(api, _ALICE)
        r = api.get(f"{_BASE}/{pid}/css", headers=_BOB)
        assert r.status_code == 404

    def test_two_owners_are_isolated(self, api: TestClient) -> None:
        alice_pid = _create(api, _ALICE, name="Alice")
        bob_pid = _create(api, _BOB, name="Bob")
        # Each owner reads only their own; neither can read the other's.
        assert api.get(f"{_BASE}/{alice_pid}", headers=_ALICE).json()["name"] == "Alice"
        assert api.get(f"{_BASE}/{bob_pid}", headers=_BOB).json()["name"] == "Bob"
        assert api.get(f"{_BASE}/{bob_pid}", headers=_ALICE).status_code == 404
        assert api.get(f"{_BASE}/{alice_pid}", headers=_BOB).status_code == 404

    def test_owner_retains_full_drive(self, api: TestClient) -> None:
        pid = _create(api, _ALICE, name="Before")
        assert api.get(f"{_BASE}/{pid}", headers=_ALICE).status_code == 200
        patched = api.patch(f"{_BASE}/{pid}", headers=_ALICE, json={"name": "After"})
        assert patched.status_code == 200
        assert api.get(f"{_BASE}/{pid}", headers=_ALICE).json()["name"] == "After"
        css = api.get(f"{_BASE}/{pid}/css", headers=_ALICE)
        assert css.status_code == 200
        assert "OWNER-SECRET" in css.json()["css"]

    def test_anon_is_401_on_every_route(self, api: TestClient) -> None:
        pid = _create(api, _ALICE)
        assert api.get(f"{_BASE}/{pid}").status_code == 401
        assert api.patch(f"{_BASE}/{pid}", json={"name": "x"}).status_code == 401
        assert api.get(f"{_BASE}/{pid}/css").status_code == 401


class TestOwnedProfileHelper:
    """Service-level guard: the shared `_owned_profile` raises the same 404 for a
    missing profile as for a foreign one (mirroring the route behaviour)."""

    def test_missing_raises_404(self) -> None:
        from fastapi import HTTPException

        i18ncompat._profiles.clear()
        with pytest.raises(HTTPException) as exc:
            i18ncompat._owned_profile("nope", "alice")
        assert exc.value.status_code == 404

    def test_foreign_owner_raises_404(self) -> None:
        i18ncompat._profiles.clear()
        i18ncompat._profiles["p1"] = {"id": "p1", "user_id": "alice"}
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc:
            i18ncompat._owned_profile("p1", "bob")
        assert exc.value.status_code == 404
        i18ncompat._profiles.clear()

    def test_owner_returns_profile(self) -> None:
        i18ncompat._profiles.clear()
        profile = {"id": "p1", "user_id": "alice"}
        i18ncompat._profiles["p1"] = profile
        assert i18ncompat._owned_profile("p1", "alice") is profile
        i18ncompat._profiles.clear()
