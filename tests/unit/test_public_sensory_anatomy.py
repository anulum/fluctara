# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for Addendum 4B clinical anatomy and EEG 10-20 overlays
"""Verify body variants, cited placement/physiology notes, GDPR Art. 9 limit, and EEG montages."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from tools.public_sensory_anatomy import (
    EEG_10_20_COORDS,
    FIGURE_STORAGE_KEY,
    FIGURE_VARIANTS,
    GDPR_SPECIAL_CATEGORY_NOTE,
    PHYSIOLOGY_NOTES,
    PLACEMENT_NOTES,
    PROPORTION_MODES,
    build_anatomy_payload,
    build_eeg_montages,
    render_anatomy_reference_html,
    render_figure_selector_html,
    validate_anatomy_payload,
)
from tools.public_sensory_site import (
    SensorySiteError,
    build_snapshot,
    render_html,
    validate_snapshot,
)

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceInfo, DeviceType

SENSORY_ANATOMY_JS = Path("docs/site/js/sensory-anatomy.js")
SENSORY_GUIDE_JS = Path("docs/site/js/sensory-guide.js")


def test_anatomy_payload_variants_citations_gdpr_and_eeg_montages() -> None:
    """All 3 body variants, 3 frames, primary citations, GDPR note, and EEG montages match."""
    anatomy = build_anatomy_payload(DEVICE_CATALOG)
    validate_anatomy_payload(anatomy, DEVICE_CATALOG)

    assert anatomy["storage_key"] == FIGURE_STORAGE_KEY
    assert anatomy["default_figure"] == "neutral"
    assert anatomy["default_proportion"] == "standard"
    assert len(FIGURE_VARIANTS) == 3
    assert len(PROPORTION_MODES) == 3
    assert len(PLACEMENT_NOTES) == 5
    assert len(PHYSIOLOGY_NOTES) == 5
    assert "GDPR Article 9" in GDPR_SPECIAL_CATEGORY_NOTE
    assert "no cycle tracking" in GDPR_SPECIAL_CATEGORY_NOTE.lower()

    # EEG montages match manufacturer docs and DEVICE_CATALOG verbatim.
    montages = build_eeg_montages(DEVICE_CATALOG)
    by_dt = {str(m["device_type"]): m for m in montages}
    assert by_dt["muse_2"]["electrodes"] == ["TP9", "AF7", "AF8", "TP10"]
    assert by_dt["muse_2"]["reference"] == ["Fpz"]
    assert by_dt["muse_s"]["electrodes"] == ["TP9", "AF7", "AF8", "TP10"]
    assert "Athena has not been tested" in str(by_dt["muse_s"]["note"])
    assert by_dt["enophone"]["electrodes"] == ["A2", "A1", "C4", "C3"]
    assert by_dt["enophone"]["sample_rate"] == 250
    assert by_dt["enophone"]["reference"] == []
    for native in ("muse_s", "muse_2"):
        dongle = by_dt[native + "_bled"]
        assert "BLED112" in str(dongle["label"])
        for field in ("electrodes", "reference", "sample_rate", "citation"):
            assert dongle[field] == by_dt[native][field]
    for model in ("muse_2016", "muse_2016_bled"):
        assert by_dt[model]["electrodes"] == ["TP9", "AF7", "AF8", "TP10"]
        assert by_dt[model]["reference"] == []
        assert by_dt[model]["sample_rate"] == 256
    for model in ("brainbit", "brainbit_bled"):
        assert by_dt[model]["electrodes"] == ["T3", "T4", "O1", "O2"]
        assert by_dt[model]["reference"] == ["Fpz"]
        assert by_dt[model]["sample_rate"] == 250
        assert by_dt[model]["configurable"] is False
    assert "BLED112" in str(by_dt["brainbit_bled"]["label"])
    assert by_dt["neurosity_crown"]["electrodes"] == [
        "CP3",
        "C3",
        "F5",
        "PO3",
        "PO4",
        "F6",
        "C4",
        "CP4",
    ]
    assert by_dt["neurosity_crown"]["reference"] == ["T7", "T8"]
    for dt in (
        DeviceType.OPENBCI_CYTON,
        DeviceType.OPENBCI_CYTON_DAISY,
        DeviceType.OPENBCI_GANGLION,
        DeviceType.OPENBCI_GANGLION_NATIVE,
    ):
        assert by_dt[dt.value]["electrodes"] == list(DEVICE_CATALOG[dt].channel_map)
        assert by_dt[dt.value]["configurable"] is True
        for site in DEVICE_CATALOG[dt].channel_map:
            assert site in EEG_10_20_COORDS


def test_validate_anatomy_payload_refuses_every_missing_or_drifted_field() -> None:
    """Every validation guard in ``validate_anatomy_payload`` refuses malformed or drifted data."""
    snapshot = build_snapshot()
    anatomy = snapshot["anatomy"]
    assert isinstance(anatomy, Mapping)

    with pytest.raises(SensorySiteError, match="anatomy must be a mapping"):
        validate_snapshot({**snapshot, "anatomy": "broken"})

    with pytest.raises(ValueError, match="anatomy.figures must be a sequence"):
        validate_anatomy_payload({**anatomy, "figures": "bad"}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="every anatomy.figures entry must be a mapping"):
        validate_anatomy_payload({**anatomy, "figures": ["bad"]}, DEVICE_CATALOG)

    figs = list(anatomy["figures"]) if isinstance(anatomy["figures"], Sequence) else []
    assert figs and isinstance(figs[0], Mapping)

    with pytest.raises(ValueError, match="missing silhouette_path"):
        validate_anatomy_payload(
            {**anatomy, "figures": [{**figs[0], "silhouette_path": "  "}, *figs[1:]]},
            DEVICE_CATALOG,
        )

    with pytest.raises(ValueError, match="distinct silhouette_back_path"):
        validate_anatomy_payload(
            {
                **anatomy,
                "figures": [
                    {**figs[0], "silhouette_back_path": figs[0]["silhouette_path"]},
                    *figs[1:],
                ],
            },
            DEVICE_CATALOG,
        )

    with pytest.raises(ValueError, match="missing relief_front or relief_back"):
        validate_anatomy_payload(
            {**anatomy, "figures": [{**figs[0], "relief_front": " "}, *figs[1:]]},
            DEVICE_CATALOG,
        )

    with pytest.raises(ValueError, match="missing text_alternative"):
        validate_anatomy_payload(
            {**anatomy, "figures": [{**figs[0], "text_alternative": ""}, *figs[1:]]},
            DEVICE_CATALOG,
        )

    with pytest.raises(ValueError, match="neutral/female/male"):
        validate_anatomy_payload({**anatomy, "figures": figs[:2]}, DEVICE_CATALOG)

    with pytest.raises(SensorySiteError, match="GDPR Article 9"):
        validate_snapshot({**snapshot, "anatomy": {**anatomy, "gdpr_note": "missing"}})

    with pytest.raises(ValueError, match="placement_notes must be a non-empty sequence"):
        validate_anatomy_payload({**anatomy, "placement_notes": []}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="requires a primary citation"):
        validate_anatomy_payload(
            {**anatomy, "physiology_notes": [{"id": "x", "citation": " "}]},
            DEVICE_CATALOG,
        )

    with pytest.raises(ValueError, match="eeg_montages must be a non-empty sequence"):
        validate_anatomy_payload({**anatomy, "eeg_montages": []}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="every anatomy.eeg_montages entry must be a mapping"):
        validate_anatomy_payload({**anatomy, "eeg_montages": ["bad"]}, DEVICE_CATALOG)

    montages = (
        list(anatomy["eeg_montages"]) if isinstance(anatomy["eeg_montages"], Sequence) else []
    )
    assert montages and isinstance(montages[0], Mapping)

    small_catalog: dict[DeviceType, DeviceInfo] = {
        k: v for k, v in DEVICE_CATALOG.items() if k is not DeviceType.MUSE_2
    }
    with pytest.raises(ValueError, match="unknown catalogue device 'muse_2'"):
        validate_anatomy_payload(anatomy, small_catalog)

    with pytest.raises(ValueError, match="must list electrodes"):
        validate_anatomy_payload(
            {**anatomy, "eeg_montages": [{**montages[0], "electrodes": []}, *montages[1:]]},
            DEVICE_CATALOG,
        )

    with pytest.raises(ValueError, match="unknown 10-20 site 'ZZ9'"):
        validate_anatomy_payload(
            {**anatomy, "eeg_montages": [{**montages[0], "electrodes": ["ZZ9"]}, *montages[1:]]},
            DEVICE_CATALOG,
        )

    cyton_idx = next(
        i
        for i, m in enumerate(montages)
        if isinstance(m, Mapping) and m["device_type"] == "openbci_cyton"
    )
    bad_cyton = dict(montages[cyton_idx])
    bad_cyton["electrodes"] = ["Fp1", "Fp2"]
    drifted = [*montages[:cyton_idx], bad_cyton, *montages[cyton_idx + 1 :]]
    with pytest.raises(ValueError, match="drifted from DEVICE_CATALOG channel_map"):
        validate_anatomy_payload({**anatomy, "eeg_montages": drifted}, DEVICE_CATALOG)

    with pytest.raises(ValueError, match="missing required EEG montages"):
        validate_anatomy_payload({**anatomy, "eeg_montages": montages[:3]}, DEVICE_CATALOG)


def test_anatomy_html_order_and_client_scripts_csp_hygiene() -> None:
    """Atlas sits above compatibility/goals in static HTML and JS files obey strict CSP."""
    snapshot = build_snapshot()
    html = render_html(snapshot)
    assert html.index('id="body-atlas"') < html.index('id="anatomy-reference"')
    assert html.index('id="anatomy-reference"') < html.index('id="compatibility"')
    assert html.index('id="compatibility"') < html.index('id="device-guide"')
    assert "GDPR Article 9" in html
    anatomy = snapshot["anatomy"]
    assert isinstance(anatomy, Mapping)
    assert 'data-figure="neutral"' in render_figure_selector_html()
    assert 'id="eeg-1020-svg"' in render_anatomy_reference_html(anatomy)

    for js_path in (SENSORY_ANATOMY_JS, SENSORY_GUIDE_JS):
        source = js_path.read_text(encoding="utf-8")
        assert "fetch(" not in source
        assert "XMLHttpRequest" not in source
        assert "WebSocket" not in source
        assert "innerHTML" not in source
        assert "outerHTML" not in source
        assert "insertAdjacentHTML" not in source

    # F2-F4 accessibility fixes: AAA muted contrast, zero margin captions, table semantics.
    css_text = Path("docs/site/css/sensory.css").read_text(encoding="utf-8")
    assert "--sensory-muted: #8faab0;" in css_text
    assert 'class="anatomy-guides"' not in html
    assert 'id="chest-strap-label"' not in html
    assert '<caption class="sr-only">Browser and platform transport compatibility</caption>' in html
    assert (
        '<caption class="sr-only">Every interface on the body map, with its catalogue '
        "status</caption>"
    ) in html
    assert '<th scope="row">Scalp</th>' in html
    assert '<th scope="row">Web Bluetooth</th>' in html


def test_turning_the_body_keeps_sensor_sites_on_the_same_anatomical_side() -> None:
    """The first point in a bilateral pair identifies the same ear or hand in both views."""
    from tools.public_sensory_anatomy import GENERATED_FIGURES
    from tools.public_sensory_figure import AXIS_X

    for figure in GENERATED_FIGURES.values():
        front = figure.placements["front"]
        back = figure.placements["back"]
        for key in ("eyes-gaze", "surface-emg", "wrist-emotibit"):
            assert front[key].x < AXIS_X
        for key in (
            "eyes-visual",
            "face-expression",
            "arm-glucose",
            "wrist-apollo",
            "wrist-wearables",
        ):
            assert front[key].x > AXIS_X
        # The back uses a posture marker for the combined expression site.
        assert back["face-expression"].x < AXIS_X
        assert back["face-expression"].y > front["face-expression"].y
        for key in (
            "head-imu",
            "ears-audio",
            "surface-emg",
            "arm-glucose",
            "wrist-emotibit",
            "wrist-wearables",
            "wrist-apollo",
            "hands-haptics",
        ):
            assert front[key].x + back[key].x == pytest.approx(2 * AXIS_X)
            assert front[key].y == back[key].y
        for key in ("ears-audio", "hands-haptics"):
            assert front[key].x2 == back[key].x
            assert back[key].x2 == front[key].x
            assert back[key].y2 == front[key].y


def test_deterministic_body_figure_generator_and_layout_solver() -> None:
    """Exercise all figure variants, per-variant overrides, overflow clamp, and crossing repair."""
    from tools.public_sensory_anatomy import GENERATED_FIGURES, MARKER_OVERRIDES_BY_FIGURE
    from tools.public_sensory_figure import HEAD_MARKER_SCALE, HEAD_SITE_IDS, _solve_layout

    assert set(GENERATED_FIGURES) == {"neutral", "female", "male"}
    neutral = GENERATED_FIGURES["neutral"]
    female = GENERATED_FIGURES["female"]
    male = GENERATED_FIGURES["male"]
    assert neutral.silhouette_front != female.silhouette_front
    assert neutral.silhouette_front != male.silhouette_front
    assert neutral.silhouette_back != neutral.silhouette_front
    assert female.silhouette_back != female.silhouette_front
    assert male.silhouette_back != male.silhouette_front
    assert neutral.relief_front and neutral.relief_back
    assert neutral.strap_y == 261 and female.strap_y == 268 and male.strap_y == 256
    assert len(neutral.silhouette_compact) < len(neutral.silhouette_front)
    # Relative cubic encoding must reconstruct the exact rounded integer control points.
    expected_abs = [
        round(float(tok)) for tok in re.findall(r"-?\d+(?:\.\d+)?", neutral.silhouette_front)
    ]
    rel_nums = [int(tok) for tok in re.findall(r"-?\d+", neutral.silhouette_compact)]
    rx, ry = rel_nums[0], rel_nums[1]
    reconstructed = [rx, ry]
    for idx in range(2, len(rel_nums), 6):
        dx1, dy1, dx2, dy2, dx, dy = rel_nums[idx : idx + 6]
        reconstructed.extend([rx + dx1, ry + dy1, rx + dx2, ry + dy2, rx + dx, ry + dy])
        rx += dx
        ry += dy
    assert reconstructed == expected_abs
    assert neutral.spine_back and neutral.internal_front and neutral.internal_back
    assert len(neutral.placements["front"]) == 20
    assert len(neutral.placements["back"]) == 11

    for sid in HEAD_SITE_IDS:
        assert MARKER_OVERRIDES_BY_FIGURE[sid]["neutral"]["front"].scale == HEAD_MARKER_SCALE
    assert MARKER_OVERRIDES_BY_FIGURE["body-tactile"]["neutral"]["front"].waypoints

    # Every label keeps its slot when a crowded column reaches the bottom of the figure.
    crowded = {f"r{i}": (310.0, 200.0 + i * 2.0) for i in range(16)}
    clamped = _solve_layout(crowded, side_hints={})
    assert sorted(entry[1] for entry in clamped.values()) == list(range(34, 725, 46))

    # Two anchors ordered in Y whose leader geometry crosses unless swapped.
    crossing_pair = {"upper": (250.0, 60.0), "lower": (395.0, 62.0)}
    repaired = _solve_layout(crossing_pair, side_hints={"upper": "right", "lower": "right"})
    assert repaired["lower"][1] < repaired["upper"][1]

    # Exercise max_passes=0 loop exit branch.
    unchanged = _solve_layout(crossing_pair, side_hints={}, max_passes=0)
    assert unchanged["upper"][1] < unchanged["lower"][1]


def test_slow_wave_acoustic_stimulation_decline_effect_citations() -> None:
    """Verify primary decline-effect DOIs on /sensory/ and /evidence-architecture/."""
    from tools.public_topic_content import EVIDENCE_ARCHITECTURE
    from tools.public_topic_site import render as render_topic

    by_id = {note.id: note for note in PHYSIOLOGY_NOTES}
    clas_note = by_id["clas-sws-decline-effect"]
    assert "DOI 10.1093/sleep/zsaa296" in clas_note.citation
    assert "DOI 10.3389/frsle.2023.1082253" in clas_note.citation
    assert "91.8%" in clas_note.summary
    assert "not sufficient to recommend commercially available devices" in clas_note.summary
    assert "not yet hardware-qualified" in clas_note.summary
    assert "makes no claim" in clas_note.summary.lower()

    ea_html = render_topic(EVIDENCE_ARCHITECTURE)
    assert "Wunderlin et al. (2021)" in ea_html
    assert "DOI 10.1093/sleep/zsaa296" in ea_html
    assert "Harlow et al. (2023)" in ea_html
    assert "DOI 10.3389/frsle.2023.1082253" in ea_html
    assert "91.8%" in ea_html
    assert "not sufficient to recommend commercially available devices" in ea_html
    assert "not yet hardware-qualified" in ea_html
    assert "sws_plas" in ea_html and "makes no claim" in ea_html.lower()
    assert ea_html == Path("docs/site/evidence-architecture/index.html").read_text(encoding="utf-8")
