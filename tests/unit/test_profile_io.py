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
    MAX_PROFILE_DEPTH,
    ExportFormat,
    ImportMode,
    document_problem,
    export_profile,
    import_profile,
    merge_profile,
    parse_profile_document,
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
    """Export filters sections, encodes the portable form and checksums the document."""

    def test_json_export_filters_sections(self) -> None:
        """A JSON export keeps the known sections and drops the rest."""
        result = export_profile(_PROFILE, ExportFormat.JSON)
        assert result.format == ExportFormat.JSON
        assert "secret" not in result.sections
        assert "identity" in result.sections
        assert len(result.checksum) == 16

    def test_portable_export_is_compact(self) -> None:
        """A portable export is gzip + URL-safe base64."""
        result = export_profile(_PROFILE, ExportFormat.PORTABLE)
        assert result.format == ExportFormat.PORTABLE
        assert result.data != ""

    def test_export_explicit_sections(self) -> None:
        """Given sections replace the default list."""
        result = export_profile(_PROFILE, sections=["identity"])
        assert result.sections == ["identity"]


class TestImport:
    """Import parses, warns about unknown sections and merges into a given profile."""

    def test_json_round_trip(self) -> None:
        """A JSON export imports back with its sections."""
        exported = export_profile(_PROFILE, ExportFormat.JSON)
        result = import_profile(exported.data, ExportFormat.JSON)
        assert result.success is True
        assert "identity" in result.sections_imported

    def test_portable_round_trip(self) -> None:
        """A portable export imports back with its sections."""
        exported = export_profile(_PROFILE, ExportFormat.PORTABLE)
        result = import_profile(exported.data, ExportFormat.PORTABLE)
        assert result.success is True
        assert "preferences" in result.sections_imported

    def test_parse_error(self) -> None:
        """A document that is not JSON is refused with a parse error."""
        result = import_profile("not valid json{", ExportFormat.JSON)
        assert result.success is False
        assert any("Parse error" in w for w in result.warnings)

    def test_invalid_structure(self) -> None:
        """A document that is not an object is refused."""
        result = import_profile('"just a string"', ExportFormat.JSON)
        assert result.success is False
        assert any("Invalid profile structure" in w for w in result.warnings)

    def test_unknown_sections_warned(self) -> None:
        """Unknown sections are left out with a warning."""
        result = import_profile('{"identity": {}, "bogus": 1}', ExportFormat.JSON)
        assert result.success is True
        assert any("Ignored unknown sections" in w for w in result.warnings)
        assert "bogus" not in result.sections_imported

    def test_merge_mode_updates_existing(self) -> None:
        """Merge updates a dictionary section key by key."""
        existing = {"preferences": {"theme": "light", "lang": "en"}}
        import_profile(
            '{"preferences": {"theme": "dark"}}',
            ExportFormat.JSON,
            mode=ImportMode.MERGE,
            existing=existing,
        )
        assert existing["preferences"] == {"theme": "dark", "lang": "en"}

    def test_merge_mode_sets_non_dict_section(self) -> None:
        """Merge sets a non-dictionary section."""
        existing = {"goals": ["old"]}
        import_profile(
            '{"goals": ["new"]}',
            ExportFormat.JSON,
            mode=ImportMode.MERGE,
            existing=existing,
        )
        assert existing["goals"] == ["new"]

    def test_replace_mode_clears_existing(self) -> None:
        """Replace keeps only the document's sections."""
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


class TestPlainDocumentChecks:
    """A plain document has the same size bound and holds only finite numbers."""

    def test_a_plain_document_at_the_limit_is_read(self) -> None:
        """Exactly ``MAX_PROFILE_BYTES`` of plain JSON is read."""
        parsed = parse_profile_document(_padded(MAX_PROFILE_BYTES).decode())
        assert not isinstance(parsed, str)
        assert list(parsed.sections) == ["preferences"]

    def test_one_byte_more_is_refused(self) -> None:
        """One byte more is refused with the limit named."""
        parsed = parse_profile_document(_padded(MAX_PROFILE_BYTES + 1).decode())
        assert parsed == f"Parse error: profile is larger than {MAX_PROFILE_BYTES} bytes"

    def test_the_bound_counts_utf8_bytes_not_characters(self) -> None:
        """The bound counts UTF-8 bytes, so multibyte text reaches it sooner."""
        frame = '{"goals": ""}'
        text = frame[:-2] + "é" * ((MAX_PROFILE_BYTES - len(frame)) // 2 + 1) + frame[-2:]
        assert len(text) <= MAX_PROFILE_BYTES < len(text.encode("utf-8"))
        assert isinstance(parse_profile_document(text), str)

    def test_non_finite_numbers_are_refused(self) -> None:
        """NaN, the infinities and out-of-range numbers are refused; finite ones are read."""
        for literal in ("NaN", "Infinity", "-Infinity"):
            reason = parse_profile_document('{"goals": ' + literal + "}")
            assert reason == f"Parse error: non-finite number {literal} is not allowed"
        assert parse_profile_document('{"goals": 1e999}') == (
            "Parse error: number 1e999 is out of range"
        )
        parsed = parse_profile_document('{"goals": 1.5e3}')
        assert not isinstance(parsed, str)
        assert parsed.sections == {"goals": 1500.0}


class TestMergeProfile:
    """``merge_profile`` returns a new profile and never changes or shares its inputs."""

    def test_merge_updates_dicts_and_sets_the_rest_without_touching_inputs(self) -> None:
        """Merge combines dictionaries, sets the rest and shares nothing with its inputs."""
        existing = {"preferences": {"theme": "dark", "font": "serif"}, "goals": ["a"]}
        sections = {"preferences": {"theme": "light", "nested": {"k": 1}}, "goals": ["b"]}
        merged = merge_profile(existing, sections, ImportMode.MERGE)
        assert merged == {
            "preferences": {"theme": "light", "font": "serif", "nested": {"k": 1}},
            "goals": ["b"],
        }
        assert existing == {"preferences": {"theme": "dark", "font": "serif"}, "goals": ["a"]}
        merged["preferences"]["nested"]["k"] = 2
        merged["goals"].append("c")
        assert sections == {"preferences": {"theme": "light", "nested": {"k": 1}}, "goals": ["b"]}

    def test_a_non_dict_value_replaces_a_dict_section(self) -> None:
        """Any non-dictionary value replaces a dictionary section."""
        for value in ("dark", [1, 2], None, 7):
            merged = merge_profile(
                {"preferences": {"theme": "dark"}}, {"preferences": value}, ImportMode.MERGE
            )
            assert merged == {"preferences": value}

    def test_replace_keeps_only_the_sections(self) -> None:
        """Replace drops the stored sections the document does not carry."""
        merged = merge_profile(
            {"goals": ["a"], "identity": {"n": 1}}, {"goals": ["b"]}, ImportMode.REPLACE
        )
        assert merged == {"goals": ["b"]}


class TestImportIntoAGivenProfile:
    """A given ``existing`` profile, an empty one included, takes the import in place."""

    def test_an_empty_profile_takes_the_sections(self) -> None:
        """An empty given profile takes the document's sections."""
        existing: dict[str, object] = {}
        result = import_profile('{"goals": ["focus"]}', existing=existing)
        assert result.success is True
        assert existing == {"goals": ["focus"]}

    def test_a_non_dict_section_over_a_dict_one_replaces_it(self) -> None:
        """A non-dictionary value replaces a dictionary section in place."""
        existing: dict[str, object] = {"preferences": {"theme": "dark"}}
        assert import_profile('{"preferences": "dark"}', existing=existing).success is True
        assert existing == {"preferences": "dark"}

    def test_an_unreadable_document_changes_nothing(self) -> None:
        """A refused document leaves the given profile as it was."""
        existing: dict[str, object] = {"goals": ["kept"]}
        result = import_profile('{"goals": NaN}', existing=existing)
        assert result.success is False
        assert existing == {"goals": ["kept"]}


def _nested(depth: int, inner: object = 1) -> object:
    """``depth`` objects nested inside one another around ``inner`` (built without recursion)."""
    value: object = inner
    for _ in range(depth):
        value = {"a": value}
    return value


class TestDocumentDepth:
    """A document may nest objects and arrays at most ``MAX_PROFILE_DEPTH`` levels deep."""

    def test_the_limit_passes_and_one_level_more_is_refused(self) -> None:
        """Exactly ``MAX_PROFILE_DEPTH`` levels pass; one more is refused with the limit named."""
        assert document_problem(_nested(MAX_PROFILE_DEPTH)) is None
        assert document_problem(_nested(MAX_PROFILE_DEPTH + 1)) == (
            f"nested deeper than {MAX_PROFILE_DEPTH} levels"
        )

    def test_arrays_count_as_levels_and_scalars_do_not(self) -> None:
        """Arrays add a level like objects; a scalar at the deepest level adds none."""
        value: object = "leaf"
        for _ in range(MAX_PROFILE_DEPTH):
            value = [value]
        assert document_problem(value) is None
        assert document_problem([value]) is not None

    def test_a_non_finite_float_anywhere_is_refused(self) -> None:
        """A NaN or an infinity at any depth is refused."""
        assert document_problem({"a": [1.0, {"b": float("nan")}]}) == "holds a non-finite number"
        assert document_problem({"a": float("-inf")}) == "holds a non-finite number"

    def test_a_deep_document_is_refused_when_parsed(self) -> None:
        """A 400-level document that ``json.loads`` accepts is refused before any copy."""
        text = '{"preferences": ' + '{"a": ' * 400 + "1" + "}" * 400 + "}"
        assert parse_profile_document(text) == (
            f"Parse error: profile nested deeper than {MAX_PROFILE_DEPTH} levels"
        )

    def test_a_document_too_deep_for_the_decoder_is_a_parse_error(self) -> None:
        """Nesting beyond the decoder's own limit is a parse error, not a crash."""
        text = "[" * 200_000 + "]" * 200_000
        reason = parse_profile_document(text)
        assert isinstance(reason, str)
        assert reason.startswith("Parse error:")


class TestParseReasonsNeverEchoDecoderText:
    """A refusal names what is wrong with the document, never a library's own error text."""

    def test_invalid_json_names_the_position_only(self) -> None:
        reason = parse_profile_document('{"goals": [1, 2,,]}', ExportFormat.JSON)
        assert reason == "Parse error: not valid JSON at line 1, column 17"

    def test_an_undecodable_portable_document_gets_a_fixed_reason(self) -> None:
        for document in ("not base64 !!!", "QUJD", ""):
            reason = parse_profile_document(document, ExportFormat.PORTABLE)
            assert isinstance(reason, str)
            assert reason.startswith("Parse error:")
            assert "Traceback" not in reason
            assert "binascii" not in reason
            assert "zlib" not in reason
