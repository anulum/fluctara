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

import base64
import gzip

from fluctara.platform.profile_io import (
    MAX_PROFILE_BYTES,
    ExportFormat,
    ImportMode,
    export_profile,
    import_profile,
)


def _portable(document: bytes) -> str:
    """The portable encoding of ``document``: gzip, then URL-safe base64."""
    return base64.urlsafe_b64encode(gzip.compress(document)).decode()


def _padded(size: int) -> bytes:
    """A JSON profile document of exactly ``size`` bytes."""
    frame = b'{"preferences": {"pad": ""}}'
    return frame[:-3] + b"x" * (size - len(frame)) + frame[-3:]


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


class TestPortableImportBound:
    """A portable profile inflates to no more than the JSON body limit."""

    def test_a_document_at_the_limit_is_imported(self) -> None:
        """Exactly ``MAX_PROFILE_BYTES`` once decompressed is accepted."""
        document = _padded(MAX_PROFILE_BYTES)
        result = import_profile(_portable(document), ExportFormat.PORTABLE)
        assert result.success is True
        assert result.sections_imported == ["preferences"]

    def test_one_byte_more_is_refused(self) -> None:
        """One byte beyond the limit is refused with the limit named."""
        result = import_profile(_portable(_padded(MAX_PROFILE_BYTES + 1)), ExportFormat.PORTABLE)
        assert result.success is False
        limit = f"larger than {MAX_PROFILE_BYTES} bytes once decompressed"
        assert result.warnings == [f"Parse error: portable profile is {limit}"]

    def test_a_highly_compressed_bomb_is_refused(self) -> None:
        """8 MiB of padding in a few kilobytes is refused without being expanded."""
        bomb = _portable(_padded(8 * MAX_PROFILE_BYTES))
        assert len(bomb) < 20_000
        result = import_profile(bomb, ExportFormat.PORTABLE)
        assert result.success is False
        assert "larger than" in result.warnings[0]

    def test_a_cut_stream_is_refused(self) -> None:
        """A gzip stream cut short is refused, not imported in part."""
        whole = gzip.compress(b'{"preferences": {"theme": "dark"}}')
        cut = base64.urlsafe_b64encode(whole[: len(whole) - 8]).decode()
        result = import_profile(cut, ExportFormat.PORTABLE)
        assert result.success is False
        assert result.warnings == ["Parse error: portable profile is not a complete gzip stream"]

    def test_bytes_after_the_stream_are_refused(self) -> None:
        """A second member or trailing bytes are refused, as ``gzip.decompress`` would."""
        whole = gzip.compress(b'{"preferences": {"theme": "dark"}}')
        for extra in (gzip.compress(b"{}"), b"garbage"):
            data = base64.urlsafe_b64encode(whole + extra).decode()
            result = import_profile(data, ExportFormat.PORTABLE)
            assert result.success is False
            assert result.warnings == [
                "Parse error: portable profile has data after its gzip stream"
            ]
