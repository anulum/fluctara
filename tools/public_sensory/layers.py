# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Physiological layer payload assembly and fail-closed validation
"""Assemble and validate the ``fluctara.sensory-layers.v1`` anatomical layers payload."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from tools.public_sensory.layers_cardiovascular import build_cardiovascular_paths
from tools.public_sensory.layers_musculoskeletal import (
    build_muscular_paths,
    build_skeletal_paths,
)
from tools.public_sensory.layers_neural_cutaneous import (
    build_cutaneous_paths,
    build_nervous_paths,
)
from tools.public_sensory.layers_specs import (
    ANATOMICAL_LAYERS,
    DEFAULT_BREATH_BPM,
    DEFAULT_LAYER_MODE,
    DEFAULT_PULSE_BPM,
    LAYER_MODE_ORDER,
    LAYER_MODES,
    LAYER_SYSTEM_ORDER,
    LAYERS_DISCLAIMER,
    LAYERS_SCHEMA_VERSION,
    MAX_DIAPHRAGM_EXCURSION,
    MAX_PULSE_OPACITY,
    VARIANT_IDS,
)
from tools.public_sensory_figure import (
    FIGURE_WIDTH_PARAMS,
    FigureVariantId,
    _arm_contour,
)


def _build_variant_geometry(variant_id: FigureVariantId) -> dict[str, object]:
    """Assemble anterior and posterior 5-system vector geometry for one body figure variant."""

    params = FIGURE_WIDTH_PARAMS[variant_id]
    _, arm = _arm_contour(params, dorsal=False)
    cut_front, cut_back = build_cutaneous_paths(params, arm)
    nerv_front, nerv_back = build_nervous_paths(params, arm)
    cv_front, cv_back = build_cardiovascular_paths(params, arm)
    musc_front, musc_back = build_muscular_paths(params, arm)
    skel_front, skel_back = build_skeletal_paths(params, arm)
    return {
        "front": {
            "cutaneous": cut_front,
            "nervous": nerv_front,
            "cardiovascular": cv_front,
            "muscular": musc_front,
            "skeletal": skel_front,
        },
        "back": {
            "cutaneous": cut_back,
            "nervous": nerv_back,
            "cardiovascular": cv_back,
            "muscular": musc_back,
            "skeletal": skel_back,
        },
    }


def build_layers_payload() -> dict[str, object]:
    """Build the complete ``fluctara.sensory-layers.v1`` payload for ``sensory-data.js``."""

    payload: dict[str, object] = {
        "schema": LAYERS_SCHEMA_VERSION,
        "default_mode": DEFAULT_LAYER_MODE,
        "disclaimer": LAYERS_DISCLAIMER,
        "dynamics": {
            "default_breath_bpm": DEFAULT_BREATH_BPM,
            "default_pulse_bpm": DEFAULT_PULSE_BPM,
            "max_pulse_opacity": MAX_PULSE_OPACITY,
            "max_diaphragm_excursion": MAX_DIAPHRAGM_EXCURSION,
        },
        "systems": [spec.to_dict() for spec in ANATOMICAL_LAYERS],
        "modes": [mode.to_dict() for mode in LAYER_MODES],
        "variants": {vid: _build_variant_geometry(vid) for vid in VARIANT_IDS},
    }
    validate_layers_payload(payload)
    return payload


def _validate_pulse_tracks(variant_id: str, raw_tracks: object) -> None:
    if not isinstance(raw_tracks, Sequence) or isinstance(raw_tracks, str) or len(raw_tracks) < 2:
        raise ValueError(f"layers variant {variant_id!r} requires at least 2 arterial pulse tracks")
    for track in raw_tracks:
        if not isinstance(track, Sequence) or isinstance(track, str) or len(track) < 3:
            raise ValueError(f"layers variant {variant_id!r} pulse track must contain >=3 points")
        for pt in track:
            if (
                not isinstance(pt, Sequence)
                or isinstance(pt, str)
                or len(pt) != 2
                or not isinstance(pt[0], (int, float))
                or not isinstance(pt[1], (int, float))
                or not (0.0 <= float(pt[0]) <= 460.0)
                or not (40.0 <= float(pt[1]) <= 740.0)
            ):
                raise ValueError(
                    f"layers variant {variant_id!r} pulse track point out of figure bounds: {pt!r}"
                )


def _validate_variant_views(variant_id: str, raw_variant: object) -> None:
    if not isinstance(raw_variant, Mapping):
        raise ValueError(f"layers variant {variant_id!r} must be a mapping")
    for view in ("front", "back"):
        view_map = raw_variant.get(view)
        if not isinstance(view_map, Mapping):
            raise ValueError(f"layers variant {variant_id!r} missing {view!r} geometry")
        for sys_id in LAYER_SYSTEM_ORDER:
            bucket = view_map.get(sys_id)
            if not isinstance(bucket, Mapping) or not bucket:
                raise ValueError(f"layers variant {variant_id!r}/{view} missing system {sys_id!r}")
            for key, val in bucket.items():
                if isinstance(val, str) and not val.strip():
                    raise ValueError(
                        f"layers variant {variant_id!r}/{view}/{sys_id}.{key} is empty"
                    )
        if view == "front":
            cv_front = view_map["cardiovascular"]
            assert isinstance(cv_front, Mapping)
            _validate_pulse_tracks(variant_id, cv_front.get("pulse_tracks"))


def validate_layers_payload(payload: Mapping[str, object]) -> None:
    """Refuse malformed schemas, uncited systems, unsafe brightness, or missing variant paths."""

    if payload.get("schema") != LAYERS_SCHEMA_VERSION:
        raise ValueError(f"layers.schema must equal {LAYERS_SCHEMA_VERSION!r}")
    if payload.get("default_mode") != DEFAULT_LAYER_MODE:
        raise ValueError(f"layers.default_mode must equal {DEFAULT_LAYER_MODE!r}")
    disclaimer = str(payload.get("disclaimer", "")).lower()
    if "not a medical device" not in disclaimer:
        raise ValueError("layers.disclaimer must state the non-medical limit explicitly")

    dynamics = payload.get("dynamics")
    if not isinstance(dynamics, Mapping):
        raise ValueError("layers.dynamics must be a mapping")
    max_op = dynamics.get("max_pulse_opacity")
    if not isinstance(max_op, (int, float)) or float(max_op) > MAXIMUM_VISUAL_BRIGHTNESS:
        raise ValueError("layers.dynamics.max_pulse_opacity exceeds MAXIMUM_VISUAL_BRIGHTNESS")

    systems = payload.get("systems")
    if not isinstance(systems, Sequence) or isinstance(systems, str):
        raise ValueError("layers.systems must be a sequence")
    seen_systems: list[str] = []
    for item in systems:
        if not isinstance(item, Mapping):
            raise ValueError("every layers.systems entry must be a mapping")
        if not str(item.get("citation", "")).strip():
            raise ValueError(f"layer system {item.get('id')!r} requires a primary citation")
        seen_systems.append(str(item.get("id", "")))
    if tuple(seen_systems) != LAYER_SYSTEM_ORDER:
        raise ValueError(f"layers.systems must match {LAYER_SYSTEM_ORDER}, got {seen_systems}")

    modes = payload.get("modes")
    if not isinstance(modes, Sequence) or isinstance(modes, str):
        raise ValueError("layers.modes must be a sequence")
    seen_modes: list[str] = []
    for mode in modes:
        if not isinstance(mode, Mapping):
            raise ValueError("every layers.modes entry must be a mapping")
        seen_modes.append(str(mode.get("id", "")))
    if tuple(seen_modes) != LAYER_MODE_ORDER:
        raise ValueError(f"layers.modes must match {LAYER_MODE_ORDER}, got {seen_modes}")

    variants = payload.get("variants")
    if not isinstance(variants, Mapping):
        raise ValueError("layers.variants must be a mapping")
    if set(variants.keys()) != set(VARIANT_IDS):
        raise ValueError(f"layers.variants must contain {VARIANT_IDS}, got {sorted(variants)}")
    for vid in VARIANT_IDS:
        _validate_variant_views(vid, variants[vid])
