# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Profile IO
"""Tests for portable profile export/import.

Covers JSON and portable (gzip + base64) export with section filtering and
checksums, the export→import round-trip, import parse-error and
invalid-structure handling, unknown-section warnings, and merge and replace
import modes against an existing profile. The module is pure logic with no
Rust path.
"""

from __future__ import annotations

from fluctara.platform.profile_io import (
    ExportFormat,
    ImportMode,
    export_profile,
    import_profile,
)

_PROFILE = {
    "identity": {"name": "Alice"},
    "preferences": {"theme": "dark"},
    "goals": ["focus"],
    "secret": "should be dropped",
}


class TestExport:
    def test_json_export_filters_sections(self) -> None:
        result = export_profile(_PROFILE, ExportFormat.JSON)
        assert result.format == ExportFormat.JSON
        assert "secret" not in result.sections
        assert "identity" in result.sections
        assert len(result.checksum) == 16

    def test_portable_export_is_compact(self) -> None:
        result = export_profile(_PROFILE, ExportFormat.PORTABLE)
        assert result.format == ExportFormat.PORTABLE
        assert result.data != ""

    def test_export_explicit_sections(self) -> None:
        result = export_profile(_PROFILE, sections=["identity"])
        assert result.sections == ["identity"]


class TestImport:
    def test_json_round_trip(self) -> None:
        exported = export_profile(_PROFILE, ExportFormat.JSON)
        result = import_profile(exported.data, ExportFormat.JSON)
        assert result.success is True
        assert "identity" in result.sections_imported

    def test_portable_round_trip(self) -> None:
        exported = export_profile(_PROFILE, ExportFormat.PORTABLE)
        result = import_profile(exported.data, ExportFormat.PORTABLE)
        assert result.success is True
        assert "preferences" in result.sections_imported

    def test_parse_error(self) -> None:
        result = import_profile("not valid json{", ExportFormat.JSON)
        assert result.success is False
        assert any("Parse error" in w for w in result.warnings)

    def test_invalid_structure(self) -> None:
        result = import_profile('"just a string"', ExportFormat.JSON)
        assert result.success is False
        assert any("Invalid profile structure" in w for w in result.warnings)

    def test_unknown_sections_warned(self) -> None:
        result = import_profile('{"identity": {}, "bogus": 1}', ExportFormat.JSON)
        assert result.success is True
        assert any("Ignored unknown sections" in w for w in result.warnings)
        assert "bogus" not in result.sections_imported

    def test_merge_mode_updates_existing(self) -> None:
        existing = {"preferences": {"theme": "light", "lang": "en"}}
        import_profile(
            '{"preferences": {"theme": "dark"}}',
            ExportFormat.JSON,
            mode=ImportMode.MERGE,
            existing=existing,
        )
        assert existing["preferences"] == {"theme": "dark", "lang": "en"}

    def test_merge_mode_sets_non_dict_section(self) -> None:
        existing = {"goals": ["old"]}
        import_profile(
            '{"goals": ["new"]}',
            ExportFormat.JSON,
            mode=ImportMode.MERGE,
            existing=existing,
        )
        assert existing["goals"] == ["new"]

    def test_replace_mode_clears_existing(self) -> None:
        existing = {"identity": {"name": "Old"}, "stale": 1}
        import_profile(
            '{"identity": {"name": "New"}}',
            ExportFormat.JSON,
            mode=ImportMode.REPLACE,
            existing=existing,
        )
        assert existing == {"identity": {"name": "New"}}
