# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chakra Frequency
"""REST endpoints for chakra frequencies and SCPN mapping."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException

from fluctara.first_use import made_once

if TYPE_CHECKING:
    from fluctara.atlas.body_atlas import BodyAtlas

router = APIRouter(prefix="/api/v1/chakra", tags=["chakra"])

_engine: BodyAtlas | None = None

_RECOMMENDED_BEATS: dict[int, float] = {
    1: 7.83,
    2: 8.0,
    3: 10.0,
    4: 10.5,
    5: 12.0,
    6: 6.0,
    7: 40.0,
}

_CHAKRA_REFERENCE: tuple[dict[str, Any], ...] = (
    {
        "chakra_id": 1,
        "key": "root",
        "name": "Root",
        "sanskrit": "Muladhara",
        "frequency": 396.0,
        "colour": "#FF0000",
        "element": "earth",
        "domain": "stability",
    },
    {
        "chakra_id": 2,
        "key": "sacral",
        "name": "Sacral",
        "sanskrit": "Svadhisthana",
        "frequency": 417.0,
        "colour": "#FF8C00",
        "element": "water",
        "domain": "creativity",
    },
    {
        "chakra_id": 3,
        "key": "solar_plexus",
        "name": "Solar Plexus",
        "sanskrit": "Manipura",
        "frequency": 528.0,
        "colour": "#FFD700",
        "element": "fire",
        "domain": "will",
    },
    {
        "chakra_id": 4,
        "key": "heart",
        "name": "Heart",
        "sanskrit": "Anahata",
        "frequency": 639.0,
        "colour": "#00FF00",
        "element": "air",
        "domain": "connection",
    },
    {
        "chakra_id": 5,
        "key": "throat",
        "name": "Throat",
        "sanskrit": "Vishuddha",
        "frequency": 741.0,
        "colour": "#00BFFF",
        "element": "ether",
        "domain": "expression",
    },
    {
        "chakra_id": 6,
        "key": "third_eye",
        "name": "Third Eye",
        "sanskrit": "Ajna",
        "frequency": 852.0,
        "colour": "#4B0082",
        "element": "light",
        "domain": "insight",
    },
    {
        "chakra_id": 7,
        "key": "crown",
        "name": "Crown",
        "sanskrit": "Sahasrara",
        "frequency": 963.0,
        "colour": "#9400D3",
        "element": "consciousness",
        "domain": "unity",
    },
)

_CHAKRA_ALIASES: dict[str, int] = {
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
    "7": 7,
    "root": 1,
    "muladhara": 1,
    "sacral": 2,
    "svadhisthana": 2,
    "solar_plexus": 3,
    "manipura": 3,
    "heart": 4,
    "anahata": 4,
    "throat": 5,
    "vishuddha": 5,
    "third_eye": 6,
    "ajna": 6,
    "crown": 7,
    "sahasrara": 7,
}

_REFERENCE_BY_ID = {entry["chakra_id"]: entry for entry in _CHAKRA_REFERENCE}
_REFERENCE_BY_KEY = {entry["key"]: entry for entry in _CHAKRA_REFERENCE}

_LAYER_TO_CHAKRA: dict[int, int] = {
    1: 1,
    2: 1,
    3: 2,
    4: 3,
    5: 3,
    6: 4,
    7: 4,
    8: 5,
    9: 5,
    10: 6,
    11: 6,
    12: 6,
    13: 7,
    14: 7,
    15: 7,
    16: 7,
}

_DOMAIN_BY_KEY = {
    "root": "stability",
    "sacral": "creativity",
    "solar_plexus": "will",
    "heart": "connection",
    "throat": "expression",
    "third_eye": "insight",
    "crown": "unity",
}

_QUESTION_TO_CHAKRA = {f"q{index}": index for index in range(1, 8)}


@made_once
def _get_engine() -> BodyAtlas:
    global _engine
    if _engine is None:
        from fluctara.atlas.body_atlas import BodyAtlas

        _engine = BodyAtlas()
    return _engine


def _reference_entry(chakra_id: int) -> dict[str, Any]:
    entry = _REFERENCE_BY_ID.get(chakra_id)
    if entry is None:
        raise HTTPException(404, f"Chakra not found: {chakra_id}")
    return entry


def _resolve_key(raw_key: Any) -> int | None:
    if isinstance(raw_key, bool):
        return None
    if isinstance(raw_key, int):
        return raw_key if raw_key in _REFERENCE_BY_ID else None
    if isinstance(raw_key, str):
        normalised = raw_key.strip().lower().replace("-", "_").replace(" ", "_")
        return _CHAKRA_ALIASES.get(normalised)
    return None


def _coerce_score(value: Any, *, chakra_key: str) -> float:
    if isinstance(value, bool):
        raise HTTPException(400, f"Invalid score for {chakra_key}")
    try:
        score = float(value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"Invalid score for {chakra_key}") from exc
    if not math.isfinite(score):
        raise HTTPException(400, f"Invalid score for {chakra_key}")
    if score < 0:
        raise HTTPException(400, f"Negative score for {chakra_key}")
    if score > 10:
        raise HTTPException(400, f"Score out of range for {chakra_key}")
    if score > 1.5:
        score /= 10.0
    return min(max(score, 0.0), 1.0)


def _coerce_answer_score(value: Any, *, chakra_key: str) -> float:
    score = _coerce_score(value, chakra_key=chakra_key)
    try:
        raw_score = float(value)
    except TypeError, ValueError:
        return score
    if 1.0 <= raw_score <= 5.0:
        return raw_score / 5.0
    return score


def _normalise_assessment(payload: dict[str, Any] | None) -> dict[int, float]:
    if not payload:
        return {}
    if not isinstance(payload, dict):
        raise HTTPException(400, "Assessment payload must be an object")

    answers = payload.get("answers")
    if isinstance(answers, list):
        return _normalise_answer_items(answers)

    source: Any = payload
    for key in ("responses", "ratings", "chakras", "assessment"):
        value = payload.get(key)
        if isinstance(value, dict):
            source = value
            break

    scores: dict[int, float] = {}
    for raw_key, raw_value in source.items():
        chakra_id = _resolve_key(raw_key)
        if chakra_id is None:
            raise HTTPException(400, f"Unknown chakra key: {raw_key}")
        entry = _reference_entry(chakra_id)
        scores[chakra_id] = _coerce_score(raw_value, chakra_key=entry["key"])
    return scores


def _normalise_answer_items(answers: list[Any]) -> dict[int, float]:
    scores: dict[int, float] = {}
    for answer in answers:
        if not isinstance(answer, dict):
            raise HTTPException(400, "Assessment answers must be objects")
        raw_key = answer.get("chakra") or answer.get("chakra_id") or answer.get("question_id")
        resolved: int | None
        if isinstance(raw_key, str) and raw_key in _QUESTION_TO_CHAKRA:
            resolved = _QUESTION_TO_CHAKRA[raw_key]
        else:
            resolved = _resolve_key(raw_key)
        if resolved is None:
            raise HTTPException(400, f"Unknown chakra key: {raw_key}")
        entry = _reference_entry(resolved)
        scores[resolved] = _coerce_answer_score(answer.get("score"), chakra_key=entry["key"])
    return scores


def _assessment_result(scores: dict[int, float]) -> dict[str, Any]:
    if not scores:
        return {
            "low_chakras": [],
            "balanced_chakras": [],
            "recommendations": ["Provide chakra scores to assess balance."],
            "overall_balance": "comprehensive_needed",
        }

    low: list[dict[str, Any]] = []
    balanced: list[dict[str, Any]] = []
    for chakra_id, score in scores.items():
        entry = _reference_entry(chakra_id)
        item = {
            "chakra_id": chakra_id,
            "name": entry["name"],
            "score": round(score, 3),
            "frequency": entry["frequency"],
        }
        if score < 0.45:
            low.append(item)
        elif score >= 0.75:
            balanced.append(item)

    average = sum(scores.values()) / len(scores)
    if len(low) == 0 and average >= 0.75:
        balance = "good"
    elif len(low) <= 2:
        balance = "needs_attention"
    else:
        balance = "comprehensive_needed"

    recommendations = []
    for item in low:
        domain = _REFERENCE_BY_ID[item["chakra_id"]]["domain"]
        recommendations.append(f"Focus on {item['name'].lower()} via {domain} work.")
    if not recommendations:
        recommendations = ["Maintain the current balance profile."]

    return {
        "low_chakras": low,
        "balanced_chakras": balanced,
        "recommendations": recommendations,
        "overall_balance": balance,
        "average_score": round(average, 3),
    }


@router.get("/frequencies/reference")
def reference_frequencies() -> Any:
    """Return the 7-chakra reference frequency, beat, colour, and domain table."""
    reference = []
    for entry in _CHAKRA_REFERENCE:
        reference.append(
            {
                "chakra_id": entry["chakra_id"],
                "key": entry["key"],
                "name": entry["name"],
                "sanskrit": entry["sanskrit"],
                "frequency": entry["frequency"],
                "recommended_beat": _RECOMMENDED_BEATS[entry["chakra_id"]],
                "duration_minutes": 15,
                "colour": entry["colour"],
                "element": entry["element"],
                "domain": entry["domain"],
            }
        )
    return {"reference": reference, "count": len(reference)}


@router.get("/{chakra_id}/frequency")
def chakra_frequency(chakra_id: str) -> Any:
    """Return frequency and entrainment metadata for one chakra by id, key, or Sanskrit alias."""
    resolved = _resolve_key(chakra_id)
    if resolved is None:
        raise HTTPException(404, f"Chakra not found: {chakra_id}")
    entry = _reference_entry(resolved)
    return {
        "chakra_id": resolved,
        "key": entry["key"],
        "name": entry["name"],
        "sanskrit": entry["sanskrit"],
        "frequency": entry["frequency"],
        "frequency_hz": entry["frequency"],
        "recommended_beat": _RECOMMENDED_BEATS[resolved],
        "duration_minutes": 15,
        "colour": entry["colour"],
        "element": entry["element"],
        "domain": entry["domain"],
    }


@router.get("/scpn/mapping")
def scpn_mapping() -> Any:
    """Map SCPN layers 1–16 to their corresponding chakras, frequencies, and domains."""
    mapping: list[dict[str, Any]] = []
    layers_with_chakra: dict[str, str] = {}
    layer_to_chakra: dict[str, str] = {}
    chakra_to_layers: dict[str, list[int]] = {}
    domains: dict[str, str] = {}
    atlas = _get_engine()

    for layer in range(1, 17):
        chakra = atlas.scpn_layer_to_chakra(layer)
        if chakra is None:
            continue
        key = _CHAKRA_ALIASES.get(chakra["id"])
        if key is None:
            continue
        entry = _reference_entry(key)
        domain = entry["domain"]
        mapping.append(
            {
                "layer": layer,
                "chakra_id": entry["chakra_id"],
                "name": entry["name"],
                "domain": domain,
                "frequency": entry["frequency"],
                "sanskrit": entry["sanskrit"],
            }
        )
        layers_with_chakra[str(layer)] = entry["name"]
        layer_to_chakra[str(layer)] = entry["key"]
        chakra_to_layers.setdefault(entry["key"], []).append(layer)
        domains[entry["key"]] = domain

    return {
        "mapping": mapping,
        "layers_with_chakra": layers_with_chakra,
        "layer_to_chakra": layer_to_chakra,
        "chakra_to_layers": chakra_to_layers,
        "domains": domains,
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.post("/assessment")
def assessment(payload: dict[str, Any] | None = None) -> Any:
    """Normalise chakra scores or answer items and return balance summary recommendations."""
    scores = _normalise_assessment(payload)
    return _assessment_result(scores)
