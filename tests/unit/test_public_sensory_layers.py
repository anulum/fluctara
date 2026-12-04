# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for the 5-system physiological body atlas layer generator
"""Verify 100% branch coverage, primary citations, bounds, and strict-CSP JS hygiene."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from tools.public_sensory import build_layers_payload, validate_layers_payload
from tools.public_sensory.layers_specs import (
    ANATOMICAL_LAYERS,
    DEFAULT_LAYER_MODE,
    LAYER_MODE_ORDER,
    LAYER_MODES,
    LAYER_SYSTEM_ORDER,
    LAYERS_SCHEMA_VERSION,
    MAX_PULSE_OPACITY,
)
from tools.public_sensory_site import SensorySiteError, build_snapshot, validate_snapshot

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS

SENSORY_LAYERS_JS = Path("docs/site/js/sensory-layers.js")


def _clone_layers() -> dict[str, Any]:
    return copy.deepcopy(build_layers_payload())


def test_layers_payload_structure_citations_and_csp_hygiene() -> None:
    """All 5 physiological systems, 7 modes, 3 variants, and strict-CSP JS checks pass."""

    payload = build_layers_payload()
    validate_layers_payload(payload)

    assert payload["schema"] == LAYERS_SCHEMA_VERSION
    assert payload["default_mode"] == DEFAULT_LAYER_MODE
    assert MAX_PULSE_OPACITY <= MAXIMUM_VISUAL_BRIGHTNESS
    assert len(ANATOMICAL_LAYERS) == 5
    assert len(LAYER_MODES) == 7
    assert tuple(spec.id for spec in ANATOMICAL_LAYERS) == LAYER_SYSTEM_ORDER
    assert tuple(mode.id for mode in LAYER_MODES) == LAYER_MODE_ORDER

    variants = payload["variants"]
    assert isinstance(variants, Mapping)
    assert set(variants.keys()) == {"neutral", "female", "male"}
    # Distinct body proportions yield distinct variant geometries.
    neutral_front = variants["neutral"]["front"]
    female_front = variants["female"]["front"]
    male_front = variants["male"]["front"]
    assert isinstance(neutral_front, Mapping)
    assert isinstance(female_front, Mapping)
    assert isinstance(male_front, Mapping)
    assert neutral_front["cardiovascular"]["arteries"] != female_front["cardiovascular"]["arteries"]
    assert neutral_front["cardiovascular"]["arteries"] != male_front["cardiovascular"]["arteries"]

    # Primary academic citations are carried verbatim for every physiological system.
    systems = payload["systems"]
    assert isinstance(systems, Sequence)
    all_citations = " ".join(str(item["citation"]) for item in systems if isinstance(item, Mapping))
    for author in ("Vallbo", "Berthoud", "Mukkamala", "Hermens", "Jasper"):
        assert author in all_citations

    # Client layer controller obeys strict CSP (zero network calls, zero innerHTML, zero .style).
    source = SENSORY_LAYERS_JS.read_text(encoding="utf-8")
    for forbidden in (
        "fetch(",
        "XMLHttpRequest",
        "WebSocket",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        ".style.",
        "setAttribute('style'",
        'setAttribute("style"',
    ):
        assert forbidden not in source, f"forbidden strict-CSP pattern in JS: {forbidden}"


def test_validate_layers_payload_refuses_every_malformed_or_unsafe_structure() -> None:
    """Every validation guard in ``validate_layers_payload`` fails closed with a clear message."""

    bad_schema = _clone_layers()
    bad_schema["schema"] = "fluctara.sensory-layers.v0"
    with pytest.raises(ValueError, match="layers.schema must equal"):
        validate_layers_payload(bad_schema)

    bad_mode = _clone_layers()
    bad_mode["default_mode"] = "unknown"
    with pytest.raises(ValueError, match="layers.default_mode must equal"):
        validate_layers_payload(bad_mode)

    bad_disc = _clone_layers()
    bad_disc["disclaimer"] = "clinical imaging tool"
    with pytest.raises(ValueError, match="non-medical limit"):
        validate_layers_payload(bad_disc)

    bad_dyn_type = _clone_layers()
    bad_dyn_type["dynamics"] = []
    with pytest.raises(ValueError, match="layers.dynamics must be a mapping"):
        validate_layers_payload(bad_dyn_type)

    bad_op_high = _clone_layers()
    bad_op_high["dynamics"]["max_pulse_opacity"] = 0.99
    with pytest.raises(ValueError, match="MAXIMUM_VISUAL_BRIGHTNESS"):
        validate_layers_payload(bad_op_high)

    bad_op_str = _clone_layers()
    bad_op_str["dynamics"]["max_pulse_opacity"] = "0.5"
    with pytest.raises(ValueError, match="MAXIMUM_VISUAL_BRIGHTNESS"):
        validate_layers_payload(bad_op_str)

    bad_sys_type = _clone_layers()
    bad_sys_type["systems"] = "not-a-sequence"
    with pytest.raises(ValueError, match="layers.systems must be a sequence"):
        validate_layers_payload(bad_sys_type)

    bad_sys_entry = _clone_layers()
    bad_sys_entry["systems"] = ["broken"]
    with pytest.raises(ValueError, match="every layers.systems entry must be a mapping"):
        validate_layers_payload(bad_sys_entry)

    bad_sys_cite = _clone_layers()
    bad_sys_cite["systems"][0]["citation"] = "   "
    with pytest.raises(ValueError, match="requires a primary citation"):
        validate_layers_payload(bad_sys_cite)

    bad_sys_order = _clone_layers()
    bad_sys_order["systems"] = bad_sys_order["systems"][:3]
    with pytest.raises(ValueError, match="layers.systems must match"):
        validate_layers_payload(bad_sys_order)

    bad_modes_type = _clone_layers()
    bad_modes_type["modes"] = "bad"
    with pytest.raises(ValueError, match="layers.modes must be a sequence"):
        validate_layers_payload(bad_modes_type)

    bad_modes_entry = _clone_layers()
    bad_modes_entry["modes"] = ["bad"]
    with pytest.raises(ValueError, match="every layers.modes entry must be a mapping"):
        validate_layers_payload(bad_modes_entry)

    bad_modes_order = _clone_layers()
    bad_modes_order["modes"] = bad_modes_order["modes"][:2]
    with pytest.raises(ValueError, match="layers.modes must match"):
        validate_layers_payload(bad_modes_order)

    bad_vars_type = _clone_layers()
    bad_vars_type["variants"] = []
    with pytest.raises(ValueError, match="layers.variants must be a mapping"):
        validate_layers_payload(bad_vars_type)

    bad_vars_keys = _clone_layers()
    del bad_vars_keys["variants"]["male"]
    with pytest.raises(ValueError, match="layers.variants must contain"):
        validate_layers_payload(bad_vars_keys)

    bad_var_entry = _clone_layers()
    bad_var_entry["variants"]["neutral"] = "bad"
    with pytest.raises(ValueError, match="must be a mapping"):
        validate_layers_payload(bad_var_entry)

    bad_view = _clone_layers()
    bad_view["variants"]["neutral"]["back"] = "bad"
    with pytest.raises(ValueError, match="missing 'back' geometry"):
        validate_layers_payload(bad_view)

    bad_bucket = _clone_layers()
    bad_bucket["variants"]["neutral"]["front"]["nervous"] = {}
    with pytest.raises(ValueError, match="missing system 'nervous'"):
        validate_layers_payload(bad_bucket)

    bad_empty_path = _clone_layers()
    bad_empty_path["variants"]["neutral"]["front"]["nervous"]["vagus"] = "  "
    with pytest.raises(ValueError, match="vagus is empty"):
        validate_layers_payload(bad_empty_path)

    bad_tracks_short = _clone_layers()
    bad_tracks_short["variants"]["neutral"]["front"]["cardiovascular"]["pulse_tracks"] = [
        [[230, 210], [240, 220], [250, 230]]
    ]
    with pytest.raises(ValueError, match="at least 2 arterial pulse tracks"):
        validate_layers_payload(bad_tracks_short)

    bad_track_len = _clone_layers()
    bad_track_len["variants"]["neutral"]["front"]["cardiovascular"]["pulse_tracks"][0] = [
        [230, 210],
        [240, 220],
    ]
    with pytest.raises(ValueError, match="must contain >=3 points"):
        validate_layers_payload(bad_track_len)

    bad_track_oob = _clone_layers()
    bad_track_oob["variants"]["neutral"]["front"]["cardiovascular"]["pulse_tracks"][0][0] = [
        520.0,
        210.0,
    ]
    with pytest.raises(ValueError, match="out of figure bounds"):
        validate_layers_payload(bad_track_oob)

    # Verify validate_snapshot wraps layers payload failures cleanly into SensorySiteError.
    snapshot = build_snapshot()
    with pytest.raises(SensorySiteError, match="layers must be a mapping"):
        validate_snapshot({**snapshot, "layers": "bad"})
    with pytest.raises(SensorySiteError, match="layers.schema must equal"):
        validate_snapshot({**snapshot, "layers": bad_schema})
