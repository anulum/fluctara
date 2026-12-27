# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL stream metadata
"""Read saved LSL headers without substituting a stream or an inlet."""

from __future__ import annotations

import pytest

from fluctara.devices.neuro.lsl_xml import (
    default_lsl_channels,
    extract_lsl_stream_metadata,
    parse_lsl_stream_metadata,
    scale_lsl_channels,
)


def test_channel_labels_positions_and_scaling_from_a_recorded_header() -> None:
    """Decode channel labels, duplicate identifiers, electrode positions and signal scales."""
    xml = """
    <info>
      <desc>
        <manufacturer>BioLab</manufacturer>
        <model>Cap64</model>
        <channels>
          <provider>BioLab</provider>
          <channel>
            <label>Fp1</label><type>EEG</type><unit>V</unit>
            <location><X>10.5</X><Y>20.0</Y><Z>30.0</Z></location>
          </channel>
          <channel>
            <label>Fp1</label><type>EEG</type><unit>uV</unit>
            <location><x>1.0</x><y>2.0</y><z>3.0</z></location>
          </channel>
          <channel>
            <label>!!!</label><type>ECG</type><unit>mV</unit>
            <location><X>bad</X><Y>0</Y><Z>0</Z></location>
          </channel>
          <channel>
            <label>GSR1</label><type>GSR</type><unit>mS</unit>
            <location><X>nan</X><Y>0</Y><Z>0</Z></location>
          </channel>
          <channel>
            <label>Aux</label><type>Resp</type>
            <location><X>1</X></location>
          </channel>
        </channels>
      </desc>
    </info>
    """
    meta = parse_lsl_stream_metadata(
        xml,
        fallback_name="BioEEG",
        fallback_type="EEG",
        fallback_source_id="src-1",
        nominal_srate=256.0,
        channel_count=5,
    )
    assert meta.manufacturer == "BioLab"
    assert meta.model == "Cap64"
    assert meta.metadata_warning is None
    assert [c.channel_id for c in meta.channels] == ["fp1", "fp1.1", "ch_2", "gsr1", "aux"]
    assert meta.channels[0].scale_exponent == 6
    assert meta.channels[0].location_mm == (10.5, 20.0, 30.0)
    assert meta.channels[1].location_mm == (1.0, 2.0, 3.0)
    assert meta.channels[2].location_mm is None
    assert meta.channels[3].location_mm is None
    assert meta.channels[4].location_mm is None

    scaled = scale_lsl_channels([[1e-6, 2e-6], [5.0, 6.0]], meta.channels[:2])
    assert scaled[0] == pytest.approx([1.0, 2.0])
    assert scaled[1] == [5.0, 6.0]


def test_absent_and_blank_headers_use_the_same_default_channels() -> None:
    """Missing metadata and empty XML preserve the declared channel count without a warning."""
    meta_empty = parse_lsl_stream_metadata(
        "   ",
        fallback_name="Plain",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=2,
    )
    assert meta_empty.metadata_warning is None
    assert [c.channel_id for c in meta_empty.channels] == ["lsl.channel.0", "lsl.channel.1"]

    assert meta_empty == extract_lsl_stream_metadata(
        None,
        fallback_name="Plain",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=2,
    )


def test_refused_xml_supplies_a_warning_with_unscaled_defaults() -> None:
    """Keep the reason a header could not supply channel metadata."""
    meta_dtd = parse_lsl_stream_metadata(
        "<!DOCTYPE x><info/>",
        fallback_name="Unsafe",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=1,
    )
    assert meta_dtd.metadata_warning is not None
    assert "DTD or ENTITY" in meta_dtd.metadata_warning

    assert meta_dtd.channels == default_lsl_channels("EEG", 1)


def test_channel_count_mismatch_replaces_the_whole_layout() -> None:
    """Never combine a partial header with inferred channels at new indices."""
    meta_mismatch = parse_lsl_stream_metadata(
        "<info><desc><channels><channel><label>A</label></channel></channels></desc></info>",
        fallback_name="Mismatch",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=3,
    )
    assert meta_mismatch.metadata_warning is not None
    assert "declared 1 channels" in meta_mismatch.metadata_warning

    assert meta_mismatch.channels == default_lsl_channels("EEG", 3)


def test_device_identity_survives_an_absent_channel_list() -> None:
    """Keep a known manufacturer even when every channel must use defaults."""
    meta_no_ch = parse_lsl_stream_metadata(
        "<info><desc><manufacturer>Acme</manufacturer></desc></info>",
        fallback_name="NoCh",
        fallback_type="EEG",
        fallback_source_id="src",
        nominal_srate=250.0,
        channel_count=2,
    )
    assert meta_no_ch.manufacturer == "Acme"
    assert meta_no_ch.metadata_warning is None


def test_recorded_header_can_supply_an_unknown_channel_count() -> None:
    """Use all declared channels in order when no separate width is available."""
    metadata = parse_lsl_stream_metadata(
        "<info><desc><channels><channel><label>Cz</label><unit>mV</unit></channel>"
        "<channel><label>Oz</label><unit>uV</unit></channel></channels></desc></info>",
        fallback_name="Cap",
        fallback_type="EEG",
        fallback_source_id="file",
        nominal_srate=250.0,
        channel_count=0,
    )
    assert metadata.channel_count == len(metadata.channels) == 2
    assert [channel.channel_id for channel in metadata.channels] == ["cz", "oz"]
    assert metadata.metadata_warning is None
