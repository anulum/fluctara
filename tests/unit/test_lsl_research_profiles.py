# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for LSL research profiles and bounded <desc> XML auto-mapping
"""Unit tests for 15 LSL research profiles, UCUM case safety, dimensions, and XML bounds."""

from __future__ import annotations

import json
import subprocess
import sys
import time

import pytest

from fluctara.api.v1 import experiment_studio_lsl_profiles as lsl_router_mod
from fluctara.devices.neuro import lsl_profiles
from fluctara.devices.neuro.lsl_profiles import (
    LSL_RESEARCH_PROFILES,
    MAX_LSL_XML_BYTES,
    MAX_XML_DEPTH,
    LslUnitDimensionMismatchError,
    LslUnsupportedLocationUnitError,
    LslUnsupportedUnitError,
    normalise_lsl_unit,
    parse_lsl_desc_xml,
    resolve_lsl_location_unit_scale_mm,
    resolve_lsl_unit,
    validate_lsl_channel_unit_dimension,
)


def test_all_fifteen_lsl_research_profiles_match_and_stay_unqualified() -> None:
    """Every catalogued LSL research profile is unqualified and auto-matches vendor XML headers."""
    assert len(LSL_RESEARCH_PROFILES) == 15
    assert lsl_router_mod.MAX_LSL_XML_BYTES == MAX_LSL_XML_BYTES
    for profile in LSL_RESEARCH_PROFILES:
        assert profile.qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
        assert profile.min_channels >= 1
        assert profile.max_channels >= profile.min_channels
        assert profile.nominal_srate_hz > 0.0
        xml = (
            '<?xml version="1.0"?>'
            "<!-- vendor header fixture -->"
            "<info>"
            f"<name>{profile.model}</name>"
            f"<type>{profile.primary_modality}</type>"
            f"<nominal_srate>{profile.nominal_srate_hz}</nominal_srate>"
            "<desc>"
            f"<manufacturer>{profile.manufacturer}</manufacturer>"
            f"<cap><labelscheme>{profile.montage_scheme}</labelscheme></cap>"
            "<channels><channel>"
            "<label>Cz</label>"
            f"<unit>{profile.default_ucum_unit}</unit>"
            f"<type>{profile.primary_modality}</type>"
            "</channel></channels>"
            "</desc></info>"
        )
        mapped = parse_lsl_desc_xml(xml)
        assert mapped.matched_profile_id == profile.profile_id
        assert mapped.manufacturer == profile.manufacturer
        assert mapped.montage_scheme == profile.montage_scheme
        assert mapped.nominal_srate_hz == pytest.approx(profile.nominal_srate_hz)
        assert len(mapped.channels) == 1
        assert mapped.channels[0].ucum_unit == profile.default_ucum_unit
        assert mapped.channels[0].physical_dimension == "voltage"


def test_normalise_lsl_unit_case_sensitive_ucum_spelled_words_and_refusals() -> None:
    """UCUM symbols match case-sensitively; spelled-out names fold case; others fail closed."""
    cases = [
        ("uV", "uV", 1.0, 0.0, "voltage"),
        ("µV", "uV", 1.0, 0.0, "voltage"),
        ("μV", "uV", 1.0, 0.0, "voltage"),
        ("microvolts", "uV", 1.0, 0.0, "voltage"),
        ("MicroVolts", "uV", 1.0, 0.0, "voltage"),
        ("mV", "uV", 1000.0, 0.0, "voltage"),
        ("V", "uV", 1_000_000.0, 0.0, "voltage"),
        ("nV", "uV", 0.001, 0.0, "voltage"),
        ("uS", "uS", 1.0, 0.0, "conductance"),
        ("mS", "uS", 1000.0, 0.0, "conductance"),
        ("S", "uS", 1_000_000.0, 0.0, "conductance"),
        ("MilliSiemens", "uS", 1000.0, 0.0, "conductance"),
        ("Cel", "Cel", 1.0, 0.0, "temperature"),
        ("degC", "Cel", 1.0, 0.0, "temperature"),
        ("°C", "Cel", 1.0, 0.0, "temperature"),
        ("[degF]", "Cel", 5.0 / 9.0, -160.0 / 9.0, "temperature"),
        ("degF", "Cel", 5.0 / 9.0, -160.0 / 9.0, "temperature"),
        ("K", "Cel", 1.0, -273.15, "temperature"),
        ("Celsius", "Cel", 1.0, 0.0, "temperature"),
        ("ms", "ms", 1.0, 0.0, "time"),
        ("s", "ms", 1000.0, 0.0, "time"),
        ("us", "ms", 0.001, 0.0, "time"),
        ("µs", "ms", 0.001, 0.0, "time"),
        ("Milliseconds", "ms", 1.0, 0.0, "time"),
        ("mm[Hg]", "mm[Hg]", 1.0, 0.0, "pressure"),
        ("mmHg", "mm[Hg]", 1.0, 0.0, "pressure"),
        ("%", "%", 1.0, 0.0, "ratio"),
        ("percent", "%", 1.0, 0.0, "ratio"),
        ("bpm", "1/min", 1.0, 0.0, "rate"),
        ("1/min", "1/min", 1.0, 0.0, "rate"),
        ("{beats}/min", "1/min", 1.0, 0.0, "rate"),
        ("m/s^2", "m/s2", 1.0, 0.0, "acceleration"),
        ("rad/s", "rad/s", 1.0, 0.0, "angular_velocity"),
        ("deg/s", "deg/s", 1.0, 0.0, "angular_velocity"),
    ]
    for raw, expected_ucum, expected_scale, expected_offset, expected_dim in cases:
        ucum, scale, offset, dim = resolve_lsl_unit(raw)
        assert ucum == expected_ucum
        assert scale == pytest.approx(expected_scale)
        assert offset == pytest.approx(expected_offset)
        assert dim == expected_dim
        assert normalise_lsl_unit(raw) == (ucum, scale, offset)

    # Verify Fahrenheit affine mapping at 98.6 F -> 37.0 C and Kelvin at 310.15 K -> 37.0 C
    _, f_scale, f_offset = normalise_lsl_unit("[degF]")
    assert 98.6 * f_scale + f_offset == pytest.approx(37.0, abs=1e-6)
    _, k_scale, k_offset = normalise_lsl_unit("K")
    assert 310.15 * k_scale + k_offset == pytest.approx(37.0, abs=1e-6)

    # Refuse blank, unknown, and miscased UCUM symbols (no silent case collisions)
    for bad in ("", "   ", "MV", "mv", "uv", "v", "c", "C", "f", "F", "MS", "furlongs"):
        with pytest.raises(LslUnsupportedUnitError, match="Unsupported LSL physical unit"):
            normalise_lsl_unit(bad)


def test_channel_type_and_unit_dimension_probe_cases() -> None:
    """Validate all seven case-sensitivity and type-to-dimension channel mapping cases."""

    def _single_ch_xml(unit: str, ch_type: str) -> str:
        return (
            "<desc><channels><channel>"
            f"<label>Ch0</label><unit>{unit}</unit><type>{ch_type}</type>"
            "</channel></channels></desc>"
        )

    # 1. RR interval in milliseconds -> ms x1.0
    rr = parse_lsl_desc_xml(_single_ch_xml("ms", "RR"))
    assert rr.channels[0].ucum_unit == "ms"
    assert rr.channels[0].scale_to_ucum == pytest.approx(1.0)
    assert rr.channels[0].physical_dimension == "time"

    # 2. Pulse interval in microseconds on generic Misc channel -> ms x0.001
    misc_us = parse_lsl_desc_xml(_single_ch_xml("us", "Misc"))
    assert misc_us.channels[0].ucum_unit == "ms"
    assert misc_us.channels[0].scale_to_ucum == pytest.approx(0.001)
    assert misc_us.channels[0].physical_dimension == "time"

    # 3. EDA in millisiemens (case-correct mS) -> uS x1000.0
    eda_ms = parse_lsl_desc_xml(_single_ch_xml("mS", "EDA"))
    assert eda_ms.channels[0].ucum_unit == "uS"
    assert eda_ms.channels[0].scale_to_ucum == pytest.approx(1000.0)
    assert eda_ms.channels[0].physical_dimension == "conductance"

    # 4. EDA in microsiemens (case-correct uS) -> uS x1.0
    eda_us = parse_lsl_desc_xml(_single_ch_xml("uS", "EDA"))
    assert eda_us.channels[0].ucum_unit == "uS"
    assert eda_us.channels[0].scale_to_ucum == pytest.approx(1.0)

    # 5. EEG in microvolts (XDF convention) -> uV x1.0
    eeg_uv = parse_lsl_desc_xml(_single_ch_xml("microvolts", "EEG"))
    assert eeg_uv.channels[0].ucum_unit == "uV"
    assert eeg_uv.channels[0].scale_to_ucum == pytest.approx(1.0)

    # 6. EEG declared in megavolts (MV) -> refused as unsupported unit
    with pytest.raises(LslUnsupportedUnitError, match="Unsupported LSL physical unit"):
        parse_lsl_desc_xml(_single_ch_xml("MV", "EEG"))

    # 7. EEG declared in microsiemens -> refused as channel-type / unit dimension mismatch
    with pytest.raises(LslUnitDimensionMismatchError, match="requires physical dimension"):
        parse_lsl_desc_xml(_single_ch_xml("uS", "EEG"))

    # Additional cross-modality mismatches fail closed
    for bad_unit, ch_type in (
        ("ms", "EEG"),
        ("degC", "EEG"),
        ("uV", "EDA"),
        ("uV", "Temp"),
        ("uS", "RR"),
    ):
        with pytest.raises(LslUnitDimensionMismatchError):
            parse_lsl_desc_xml(_single_ch_xml(bad_unit, ch_type))

    # Direct helper call succeeds for unrestricted and matching types
    validate_lsl_channel_unit_dimension("Misc", "uS", "conductance")
    validate_lsl_channel_unit_dimension("ECG", "mV", "voltage")


def test_parse_lsl_desc_xml_coordinates_overrides_and_generic_fallback() -> None:
    """Parser handles metre/mm coordinates, isolated <desc>, self-closing tags, and overrides."""
    info_xml = (
        "<info>"
        "<name>BrainVision LiveAmp &amp; Cap</name>"
        "<type>EEG</type>"
        "<desc>"
        "<manufacturer>Brain Products</manufacturer>"
        "<extra/>"
        "<channels>"
        "<channel>"
        "<label>Fp1</label>"
        "<unit>mV</unit>"
        "<type>EEG</type>"
        "<location><X>-0.029</X><Y>0.084</Y><Z>-0.008</Z><unit>m</unit></location>"
        "</channel>"
        "<channel>"
        "<label>Fp2</label>"
        "<unit>uV</unit>"
        "<location><X>29.0</X><Y>84.0</Y><Z>-8.0</Z><unit>mm</unit></location>"
        "</channel>"
        "</channels>"
        "</desc>"
        "</info>"
    )
    # Missing <nominal_srate> defaults to 0.0; explicit override takes precedence
    no_srate = parse_lsl_desc_xml(info_xml)
    assert no_srate.nominal_srate_hz == 0.0
    assert no_srate.stream_name == "BrainVision LiveAmp & Cap"
    assert no_srate.matched_profile_id == "brain_products_liveamp"
    assert no_srate.channels[0].scale_to_ucum == pytest.approx(1000.0)
    assert no_srate.channels[0].location_mm == pytest.approx((-29.0, 84.0, -8.0))
    assert no_srate.channels[1].location_mm == pytest.approx((29.0, 84.0, -8.0))
    assert no_srate.channels[1].channel_type == "EEG"

    overridden = parse_lsl_desc_xml(info_xml, nominal_srate_hz=512.0)
    assert overridden.nominal_srate_hz == pytest.approx(512.0)

    # Isolated <desc> with unknown vendor -> matched_profile_id is None, default type "EEG"
    desc_only = (
        "<desc>"
        "<manufacturer>Custom Lab</manufacturer>"
        "<channels><channel><label>Ch1</label><unit>uV</unit></channel></channels>"
        "</desc>"
    )
    generic = parse_lsl_desc_xml(desc_only)
    assert generic.matched_profile_id is None
    assert generic.channels[0].channel_type == "EEG"
    assert generic.channels[0].location_mm is None


def test_profile_overrides_apply_to_the_stream_and_only_fill_missing_channel_types() -> None:
    """Use the requested rate even if the vendor rate is invalid and preserve explicit types."""
    xml = (
        "<info><name>LiveAmp</name><type>EEG</type><nominal_srate>bad</nominal_srate>"
        "<desc><manufacturer>Lab &amp; Co</manufacturer><cap><labelscheme>cap</labelscheme></cap>"
        "<channels><channel><label> S1 </label><type> </type><unit>mS</unit></channel>"
        "<channel><label>Cz</label><type>EEG</type><unit>mV</unit></channel>"
        "</channels></desc></info>"
    )
    profile = parse_lsl_desc_xml(
        xml, stream_name="  local  ", stream_type=" EDA ", nominal_srate_hz=25.5
    )
    assert (profile.stream_name, profile.stream_type, profile.nominal_srate_hz) == (
        "local",
        "EDA",
        25.5,
    )
    assert profile.manufacturer == "Lab & Co"
    assert profile.montage_scheme == "cap"
    assert profile.matched_profile_id is None
    assert [(c.index, c.label, c.channel_type, c.ucum_unit) for c in profile.channels] == [
        (0, "S1", "EDA", "uS"),
        (1, "Cz", "EEG", "uV"),
    ]
    with pytest.raises(ValueError, match="nominal_srate> must be numeric"):
        parse_lsl_desc_xml(xml)


def test_profile_header_uses_the_first_direct_element_and_ignores_blank_overrides() -> None:
    """Read fields by case-insensitive name without treating nested metadata as a stream field."""
    xml = (
        "<Info><Name> source </Name><name>ignored</name><type>EDA</type>"
        "<Nominal_Srate> </Nominal_Srate><Desc><cap/><channels><channel>"
        "<label>first</label><label>ignored</label><unit>uS</unit>"
        "</channel></channels></Desc></Info>"
    )
    profile = parse_lsl_desc_xml(xml, stream_name=" ", stream_type=" ")
    assert profile.stream_name == "source"
    assert profile.stream_type == "EDA"
    assert profile.nominal_srate_hz == 0.0
    assert profile.montage_scheme == ""
    assert [(c.label, c.channel_type) for c in profile.channels] == [("first", "EDA")]


@pytest.mark.parametrize(("unit", "axis", "sign"), [("cm", 0, 1), ("m", 1, -1), ("metres", 2, 1)])
def test_location_must_remain_finite_after_conversion(unit: str, axis: int, sign: int) -> None:
    """Allow finite coordinates at the numeric limit only if they also fit in millimetres."""
    xyz = [0.5, -0.25, 0.0]
    xyz[axis] = sign * sys.float_info.max
    xml = (
        "<desc><channels><channel><label>Cz</label><unit>uV</unit>"
        f"<location><X>{xyz[0]}</X><Y>{xyz[1]}</Y><Z>{xyz[2]}</Z><unit>mm</unit></location>"
        "</channel></channels></desc>"
    )
    assert parse_lsl_desc_xml(xml).channels[0].location_mm == tuple(xyz)
    with pytest.raises(ValueError, match="finite in millimetres"):
        parse_lsl_desc_xml(xml.replace("<unit>mm</unit>", f"<unit>{unit}</unit>"))


def test_parse_lsl_location_units_scale_and_fail_closed() -> None:
    """Electrode <location><unit> scales mm/cm/m and spelled names, and refuses miscased/unknown."""

    def _loc_xml(unit_tag: str, x: str = "-2.9", y: str = "8.4", z: str = "-0.8") -> str:
        return (
            "<desc><channels><channel>"
            "<label>Fp1</label><unit>uV</unit><type>EEG</type>"
            f"<location><X>{x}</X><Y>{y}</Y><Z>{z}</Z>{unit_tag}</location>"
            "</channel></channels></desc>"
        )

    # Centimetre coordinates scale by 10 to millimetres
    cm_mapped = parse_lsl_desc_xml(_loc_xml("<unit>cm</unit>"))
    assert cm_mapped.channels[0].location_mm == pytest.approx((-29.0, 84.0, -8.0))

    # Omitted and empty <unit> default to millimetres (x1) per XDF EEG_Meta_Data
    omitted = parse_lsl_desc_xml(_loc_xml(""))
    assert omitted.channels[0].location_mm == pytest.approx((-2.9, 8.4, -0.8))
    blank = parse_lsl_desc_xml(_loc_xml("<unit>   </unit>"))
    assert blank.channels[0].location_mm == pytest.approx((-2.9, 8.4, -0.8))

    # Exact symbols and case-insensitive spelled-out names
    valid_scales = [
        ("", 1.0),
        ("mm", 1.0),
        ("cm", 10.0),
        ("m", 1000.0),
        ("millimetre", 1.0),
        ("Millimetres", 1.0),
        ("millimeter", 1.0),
        ("MILLIMETERS", 1.0),
        ("centimetre", 10.0),
        ("Centimetres", 10.0),
        ("centimeter", 10.0),
        ("CENTIMETERS", 10.0),
        ("metre", 1000.0),
        ("Metres", 1000.0),
        ("meter", 1000.0),
        ("METERS", 1000.0),
    ]
    for raw_unit, expected_scale in valid_scales:
        assert resolve_lsl_location_unit_scale_mm(raw_unit) == pytest.approx(expected_scale)
        mapped = parse_lsl_desc_xml(_loc_xml(f"<unit>{raw_unit}</unit>", "1.0", "-2.0", "0.5"))
        assert mapped.channels[0].location_mm == pytest.approx(
            (1.0 * expected_scale, -2.0 * expected_scale, 0.5 * expected_scale)
        )

    # Miscased symbols (M, CM, MM) and unknown units (in, inches, dm, px) fail closed
    for bad_unit in ("M", "CM", "MM", "Cm", "in", "inches", "dm", "px", "um"):
        with pytest.raises(LslUnsupportedLocationUnitError, match="Unsupported LSL <location>"):
            resolve_lsl_location_unit_scale_mm(bad_unit)
        with pytest.raises(LslUnsupportedLocationUnitError, match="Unsupported LSL <location>"):
            parse_lsl_desc_xml(_loc_xml(f"<unit>{bad_unit}</unit>"))


def test_profile_xml_byte_limit_counts_utf8_before_removing_comments() -> None:
    """Accept the inclusive byte limit and count every original byte in the stream header."""
    desc = "<desc><channels><channel><label>Ž1</label><unit>µV</unit></channel></channels></desc>"
    header = '<?xml version="1.0"?><!--Ž-->'
    remaining = MAX_LSL_XML_BYTES - len((header + desc).encode("utf-8"))
    xml = header.replace("-->", " " * remaining + "-->") + desc
    assert len(xml.encode("utf-8")) == MAX_LSL_XML_BYTES
    channel = parse_lsl_desc_xml(xml).channels[0]
    assert (channel.label, channel.ucum_unit) == ("Ž1", "uV")
    with pytest.raises(ValueError, match="byte ceiling"):
        parse_lsl_desc_xml(xml + " ")


def test_profile_xml_depth_includes_empty_elements_and_releases_closed_siblings() -> None:
    """Accept children at the depth limit and count an empty leaf like any other element."""
    # desc, channels and channel occupy the first three levels.
    outer = "<desc><channels><channel>"
    tail = "<label>Cz</label><unit>uV</unit></channel></channels></desc>"
    parents = MAX_XML_DEPTH - 4
    prefix = outer + "<meta>" * parents
    suffix = "</meta>" * parents + tail
    leaves = "<leaf/><leaf></leaf>" * 3
    assert parse_lsl_desc_xml(prefix + leaves + suffix).channels[0].label == "Cz"
    with pytest.raises(ValueError, match="maximum depth"):
        parse_lsl_desc_xml(prefix + "<meta><leaf/></meta>" + suffix)


def test_profile_xml_maps_plain_and_annotated_channel_elements_identically() -> None:
    """Attributes and alternate case must retain every field and the closing tag rules."""
    plain = (
        "<desc><channels><channel><label>Cz</label><unit>mV</unit><type>EEG</type>"
        "<location><X>1</X><Y>-2</Y><Z>3</Z><unit>cm</unit></location>"
        "</channel></channels></desc>"
    )
    annotated = (
        '<desc><channels><channel id="c"><Label>Cz</Label><unit kind="si">mV</unit>'
        "<Type>EEG</Type><location ><x>1</x><Y >-2</Y><z>3</z><unit >cm</unit></location>"
        "</channel></channels></desc>"
    )
    expected = parse_lsl_desc_xml(plain)
    assert expected.channels[0].location_mm == (10.0, -20.0, 30.0)
    assert parse_lsl_desc_xml(annotated) == expected
    with pytest.raises(ValueError, match="Mismatched closing XML tag"):
        parse_lsl_desc_xml(annotated.replace("</Label>", "</label>"))


def test_profile_xml_keeps_only_direct_text_in_document_order() -> None:
    """Ignore nested values while preserving adjacent text and entity decoding."""
    xml = (
        '  <?xml version="1.0"?> <!--lead--> <desc><channels><channel>'
        '<label>A<!--comment--><meta id="x">ignored</meta> &amp; B</label>'
        "<unit>m<note/>V</unit></channel></channels></desc>  "
    )
    channel = parse_lsl_desc_xml(xml).channels[0]
    assert channel.label == "A & B"
    assert (channel.raw_unit, channel.scale_to_ucum) == ("mV", 1000.0)


@pytest.mark.parametrize(
    ("suffix", "reason"),
    [
        ("tail", "outside XML root"),
        ("</desc>", "Mismatched closing XML tag"),
        ("<next>", "multiple root elements"),
        ("<", "Malformed XML tag"),
    ],
)
def test_profile_reader_checks_the_whole_document_before_mapping(suffix: str, reason: str) -> None:
    """Reject trailing structure before reporting a missing channel in the first root."""
    with pytest.raises(ValueError, match=reason):
        parse_lsl_desc_xml("<desc/>" + suffix)


def test_parse_lsl_desc_xml_fails_closed_on_malformed_or_hostile_xml() -> None:
    """Oversized payloads, DTD/ENTITY declarations, malformed tags, and bad fields fail closed."""
    with pytest.raises(ValueError, match="nominal_srate_hz"):
        parse_lsl_desc_xml("<desc/>", nominal_srate_hz=-1.0)
    with pytest.raises(ValueError, match="nominal_srate_hz"):
        parse_lsl_desc_xml("<desc/>", nominal_srate_hz=float("nan"))
    with pytest.raises(ValueError, match="byte ceiling"):
        parse_lsl_desc_xml("A" * (MAX_LSL_XML_BYTES + 1))
    with pytest.raises(ValueError, match="DOCTYPE or ENTITY"):
        parse_lsl_desc_xml("<!DOCTYPE foo><desc/>")
    with pytest.raises(ValueError, match="DOCTYPE or ENTITY"):
        parse_lsl_desc_xml("<!ENTITY x '1'><desc/>")
    with pytest.raises(ValueError, match="unclosed comment"):
        parse_lsl_desc_xml("<!-- never closed <desc/>")
    with pytest.raises(ValueError, match="outside XML root"):
        parse_lsl_desc_xml("stray text <desc/>")
    with pytest.raises(ValueError, match="Malformed XML tag"):
        parse_lsl_desc_xml("<123bad></123bad>")
    with pytest.raises(ValueError, match="Mismatched closing XML tag"):
        parse_lsl_desc_xml("<desc></wrong>")
    with pytest.raises(ValueError, match="maximum depth"):
        deep = "<a>" * (MAX_XML_DEPTH + 1) + "</a>" * (MAX_XML_DEPTH + 1)
        parse_lsl_desc_xml(deep)
    with pytest.raises(ValueError, match="multiple root elements"):
        parse_lsl_desc_xml("<desc/><desc/>")
    with pytest.raises(ValueError, match="empty or has unclosed tags"):
        parse_lsl_desc_xml("")
    with pytest.raises(ValueError, match="empty or has unclosed tags"):
        parse_lsl_desc_xml("<desc>")
    with pytest.raises(ValueError, match="Expected <info> or <desc>"):
        parse_lsl_desc_xml("<other/>")
    with pytest.raises(ValueError, match="missing required <desc>"):
        parse_lsl_desc_xml("<info><name>Test</name></info>")
    with pytest.raises(ValueError, match="must be numeric"):
        parse_lsl_desc_xml("<info><nominal_srate>bad</nominal_srate><desc/></info>")
    with pytest.raises(ValueError, match="finite and non-negative"):
        parse_lsl_desc_xml("<info><nominal_srate>-5</nominal_srate><desc/></info>")
    with pytest.raises(ValueError, match="at least one <channels><channel>"):
        parse_lsl_desc_xml("<desc><channels/></desc>")
    with pytest.raises(ValueError, match="missing a non-empty <label>"):
        parse_lsl_desc_xml("<desc><channels><channel><unit>uV</unit></channel></channels></desc>")
    with pytest.raises(ValueError, match="must declare <X>, <Y>, and <Z>"):
        parse_lsl_desc_xml(
            "<desc><channels><channel><label>Cz</label><unit>uV</unit>"
            "<location><X>1</X><Y>2</Y></location></channel></channels></desc>"
        )
    with pytest.raises(ValueError, match="coordinates must be numeric"):
        parse_lsl_desc_xml(
            "<desc><channels><channel><label>Cz</label><unit>uV</unit>"
            "<location><X>bad</X><Y>2</Y><Z>3</Z></location></channel></channels></desc>"
        )
    with pytest.raises(ValueError, match="coordinates must be finite"):
        parse_lsl_desc_xml(
            "<desc><channels><channel><label>Cz</label><unit>uV</unit>"
            "<location><X>1</X><Y>nan</Y><Z>3</Z></location></channel></channels></desc>"
        )


def test_lsl_profiles_router_and_module_defer_device_and_pylsl_imports() -> None:
    """Cold import of the LSL router never loads fluctara.devices, pylsl, SciPy, or BrainFlow."""
    script = (
        "import json, sys; "
        "import fluctara.api.v1.experiment_studio_lsl_profiles as rmod; "
        "watched = ('fluctara.devices', 'pylsl', 'scipy', 'brainflow'); "
        "before = {k: any(m == k or m.startswith(k + '.') for m in sys.modules) for k in watched}; "
        "res = rmod.list_lsl_research_profiles('test-user'); "
        "after_mod = 'fluctara.devices.neuro.lsl_profiles' in sys.modules; "
        "print(json.dumps({'before': before, 'after_mod': after_mod, "
        "'count': len(res['profiles'])}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip())
    assert data["before"] == {
        "fluctara.devices": False,
        "pylsl": False,
        "scipy": False,
        "brainflow": False,
    }
    assert data["after_mod"] is True
    assert data["count"] == 15


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("<a>", (False, "a", False)),
        ("</a>", (True, "a", False)),
        ("<a/>", (False, "a", True)),
        ('<a b="1" />', (False, "a", True)),
        ("<a\n b='2'>", (False, "a", False)),
        ("<ns:a.b-c >", (False, "ns:a.b-c", False)),
    ],
)
def test_a_well_formed_tag_is_split_into_closing_name_and_self_closing(
    token: str, expected: tuple[bool, str, bool]
) -> None:
    """Opening, closing and self-closing tags, with and without attributes."""
    assert lsl_profiles._parse_xml_tag(token) == expected


@pytest.mark.parametrize("token", ["<>", "<a", "<1a>", "< a>", "<a<b>", "<a/ >", "<a=1>", "</>"])
def test_a_malformed_tag_is_refused(token: str) -> None:
    """No closing bracket, no valid name, a nested bracket, or text glued to the name."""
    assert lsl_profiles._parse_xml_tag(token) is None


def test_a_tag_with_a_long_run_of_spaces_is_parsed_without_rescanning() -> None:
    """The former pattern took quadratic time on this input; one pass does not."""
    started = time.thread_time()
    assert lsl_profiles._parse_xml_tag("<A" + " " * 400_000 + "x") is None
    assert lsl_profiles._parse_xml_tag("<A" + " " * 400_000 + ">") == (False, "A", False)
    assert time.thread_time() - started < 2.0
