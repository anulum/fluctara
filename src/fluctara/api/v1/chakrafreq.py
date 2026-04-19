# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chakra Frequency Reference (CCW parity)
"""Chakra frequency + SCPN-layer mapping endpoints.

Mirrors CCW `/chakra/{id}/frequency`, `/chakra/frequencies/reference`,
`/chakra/scpn/mapping`, `/chakra/assessment`. Canonical seven-chakra
map reuses the solfeggio convention used elsewhere in the ecosystem.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/chakra", tags=["chakra"])


# Canonical chakra frequency map. Frequencies follow the commonly-cited
# solfeggio assignments that the SCPN documentation uses.
CHAKRAS: dict[str, dict[str, Any]] = {
    "root": {
        "id": "root",
        "sanskrit": "Muladhara",
        "location": "base of spine",
        "element": "earth",
        "frequency_hz": 396.0,
        "scpn_layers": [1],
        "colour": "#dc2626",
    },
    "sacral": {
        "id": "sacral",
        "sanskrit": "Svadhisthana",
        "location": "lower abdomen",
        "element": "water",
        "frequency_hz": 417.0,
        "scpn_layers": [2],
        "colour": "#ea580c",
    },
    "solar": {
        "id": "solar",
        "sanskrit": "Manipura",
        "location": "solar plexus",
        "element": "fire",
        "frequency_hz": 528.0,
        "scpn_layers": [3],
        "colour": "#facc15",
    },
    "heart": {
        "id": "heart",
        "sanskrit": "Anahata",
        "location": "centre of chest",
        "element": "air",
        "frequency_hz": 639.0,
        "scpn_layers": [4, 5],
        "colour": "#16a34a",
    },
    "throat": {
        "id": "throat",
        "sanskrit": "Vishuddha",
        "location": "throat",
        "element": "sound",
        "frequency_hz": 741.0,
        "scpn_layers": [6],
        "colour": "#0ea5e9",
    },
    "thirdEye": {
        "id": "thirdEye",
        "sanskrit": "Ajna",
        "location": "between eyebrows",
        "element": "light",
        "frequency_hz": 852.0,
        "scpn_layers": [7, 8, 9],
        "colour": "#4338ca",
    },
    "crown": {
        "id": "crown",
        "sanskrit": "Sahasrara",
        "location": "top of head",
        "element": "thought",
        "frequency_hz": 963.0,
        "scpn_layers": [10, 11, 12, 13, 14, 15],
        "colour": "#9333ea",
    },
}


ASSESSMENT_QUESTIONS: list[dict[str, Any]] = [
    {"id": f"q{i}", "chakra": chakra_id, "prompt": prompt}
    for i, (chakra_id, prompt) in enumerate(
        [
            ("root", "Do you feel grounded and physically secure?"),
            ("sacral", "Do you experience creativity and pleasure freely?"),
            ("solar", "Do you feel confident in your decisions?"),
            ("heart", "Do you give and receive love without resistance?"),
            ("throat", "Do you express your truth clearly?"),
            ("thirdEye", "Do you trust your intuition and inner vision?"),
            ("crown", "Do you feel connected to something greater?"),
        ],
        start=1,
    )
]


@router.get("/frequencies/reference")
async def frequencies_reference() -> dict[str, Any]:
    """Canonical seven-chakra frequency map."""
    return {
        "source": "solfeggio_canonical",
        "chakras": list(CHAKRAS.values()),
    }


@router.get("/{chakra_id}/frequency")
async def chakra_frequency(chakra_id: str) -> dict[str, Any]:
    """Frequency + metadata for a single chakra."""
    entry = CHAKRAS.get(chakra_id)
    if entry is None:
        raise HTTPException(
            404,
            f"Unknown chakra {chakra_id!r}. Valid: {sorted(CHAKRAS.keys())}",
        )
    return entry


@router.get("/scpn/mapping")
async def scpn_mapping() -> dict[str, Any]:
    """Bidirectional chakra ↔ SCPN-layer mapping."""
    layer_to_chakra: dict[int, str] = {}
    for chakra_id, meta in CHAKRAS.items():
        for layer in meta["scpn_layers"]:
            layer_to_chakra[layer] = chakra_id
    return {
        "chakra_to_layers": {chakra_id: meta["scpn_layers"] for chakra_id, meta in CHAKRAS.items()},
        "layer_to_chakra": layer_to_chakra,
    }


class AssessmentAnswer(BaseModel):
    question_id: str
    score: int = Field(..., ge=1, le=5)


class AssessmentRequest(BaseModel):
    answers: list[AssessmentAnswer]


@router.post("/assessment")
async def chakra_assessment(req: AssessmentRequest) -> dict[str, Any]:
    """Score a chakra self-assessment.

    Each answer scores 1–5; each chakra has one question. Returns
    per-chakra balance scores (0–1), the weakest and strongest chakra,
    and a suggested focus frequency.
    """
    answers_by_q = {a.question_id: a.score for a in req.answers}
    per_chakra: dict[str, float] = {}
    for q in ASSESSMENT_QUESTIONS:
        score = answers_by_q.get(q["id"])
        if score is None:
            continue
        per_chakra[q["chakra"]] = (score - 1) / 4.0  # 1–5 → 0.0–1.0

    if not per_chakra:
        raise HTTPException(422, "No valid assessment answers supplied — expected q1..q7")

    weakest_id = min(per_chakra, key=lambda c: per_chakra[c])
    strongest_id = max(per_chakra, key=lambda c: per_chakra[c])
    return {
        "scores": per_chakra,
        "weakest": {"chakra": weakest_id, "score": per_chakra[weakest_id]},
        "strongest": {
            "chakra": strongest_id,
            "score": per_chakra[strongest_id],
        },
        "suggested_focus_hz": CHAKRAS[weakest_id]["frequency_hz"],
        "suggested_focus_chakra": weakest_id,
    }
