# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile Export/Import Route Contract Tests
"""Route-level contract for the profile export/import surface at ``/api/v1/profile``.

Real end-to-end tests against ``create_app()`` — no mocks; the routes run the real
``fluctara.platform.profile_io`` helpers. These tests pin the *route contract*: that
each handler maps the request model onto the right ``ExportFormat``/``ImportMode`` and
returns the real ``asdict`` envelope faithfully (JSON and portable formats, the empty
frontend ``GET /export`` alias, merge/replace import with an existing profile, a parse
error, and the shared section catalogue). The pure export/import logic — checksum,
gzip round-trip, unknown-section warnings, structure validation — is exhaustively
covered at unit level in ``tests/unit/test_profile_io.py``; here we confirm the HTTP
layer wires to it and that ``/api/v1/profile`` is behind authentication.
"""

from __future__ import annotations

import base64
import gzip
import json

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.platform.profile_io import SECTIONS, ExportFormat, export_profile
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/profile"


def _client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('profile-user', _AUTH_SECRET)}"
    return c


class TestExport:
    def test_json_export_returns_the_real_envelope(self) -> None:
        profile = {"identity": {"name": "Ada"}, "preferences": {"theme": "dark"}}
        body = _client().post(f"{_BASE}/export", json={"profile_data": profile}).json()
        # The route returns asdict(export_profile(...)) with the default JSON format.
        assert body["format"] == "json"
        assert body["sections"] == ["identity", "preferences"]
        assert json.loads(body["data"]) == profile
        # Integrity digest matches the real helper's checksum (16 hex chars).
        assert body["checksum"] == export_profile(profile, ExportFormat.JSON).checksum
        assert len(body["checksum"]) == 16

    def test_section_filter_drops_unrequested_sections(self) -> None:
        profile = {"identity": {"name": "Ada"}, "preferences": {"theme": "dark"}}
        body = (
            _client()
            .post(
                f"{_BASE}/export",
                json={"profile_data": profile, "sections": ["identity"]},
            )
            .json()
        )
        assert body["sections"] == ["identity"]
        assert json.loads(body["data"]) == {"identity": {"name": "Ada"}}

    def test_portable_export_is_gzipped_base64_that_round_trips(self) -> None:
        profile = {"goals": {"target_hrv": 60}}
        body = (
            _client()
            .post(
                f"{_BASE}/export",
                json={"profile_data": profile, "format": "portable"},
            )
            .json()
        )
        assert body["format"] == "portable"
        # The portable envelope decodes (urlsafe base64 → gzip → JSON) back to the input.
        raw = gzip.decompress(base64.urlsafe_b64decode(body["data"])).decode()
        assert json.loads(raw) == profile


class TestExportAlias:
    def test_get_export_returns_an_empty_preferences_envelope(self) -> None:
        body = _client().get(f"{_BASE}/export").json()
        assert body["format"] == "json"
        assert body["sections"] == ["preferences"]
        assert json.loads(body["data"]) == {"preferences": {}}


class TestImport:
    def test_merge_into_existing_reports_imported_sections(self) -> None:
        payload = json.dumps({"preferences": {"theme": "light"}})
        body = (
            _client()
            .post(
                f"{_BASE}/import",
                json={
                    "data": payload,
                    "format": "json",
                    "mode": "merge",
                    "existing": {"preferences": {"theme": "dark", "font": "serif"}},
                },
            )
            .json()
        )
        assert body["success"] is True
        assert body["mode"] == "merge"
        assert body["sections_imported"] == ["preferences"]
        assert body["warnings"] == []

    def test_replace_mode_and_unknown_section_warning(self) -> None:
        payload = json.dumps({"identity": {"name": "Bo"}, "not_a_section": 1})
        body = (
            _client()
            .post(
                f"{_BASE}/import",
                json={"data": payload, "mode": "replace", "existing": {"stale": True}},
            )
            .json()
        )
        assert body["success"] is True
        assert body["mode"] == "replace"
        assert body["sections_imported"] == ["identity"]
        assert body["warnings"] == ["Ignored unknown sections: not_a_section"]

    def test_parse_error_is_reported_not_raised(self) -> None:
        body = (
            _client()
            .post(
                f"{_BASE}/import",
                json={"data": "{not valid json", "format": "json", "mode": "merge"},
            )
            .json()
        )
        assert body["success"] is False
        assert body["sections_imported"] == []
        assert body["warnings"] and body["warnings"][0].startswith("Parse error:")

    def test_portable_bomb_is_refused_not_expanded(self) -> None:
        """8 MiB of padding in a small portable body is refused at the inflate limit."""
        document = b'{"preferences": {"pad": "' + b"x" * (8 * 1_048_576) + b'"}}'
        bomb = base64.urlsafe_b64encode(gzip.compress(document)).decode()
        body = (
            _client()
            .post(f"{_BASE}/import", json={"data": bomb, "format": "portable", "mode": "merge"})
            .json()
        )
        assert body["success"] is False
        assert body["warnings"] == [
            "Parse error: portable profile is larger than 1048576 bytes once decompressed"
        ]


class TestSections:
    def test_lists_the_shared_section_catalogue(self) -> None:
        body = _client().get(f"{_BASE}/sections").json()
        assert body == {"sections": SECTIONS}
        assert body["sections"][0] == "identity"


class TestAuth:
    def test_profile_routes_require_authentication(self) -> None:
        anon = TestClient(create_app())
        assert anon.get(f"{_BASE}/sections").status_code == 401
        assert anon.post(f"{_BASE}/export", json={"profile_data": {}}).status_code == 401
