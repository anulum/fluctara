# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public anatomical reference data
"""Provide the website's pinned atlas data without shipping executable code to Devices."""

from __future__ import annotations

import base64
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

Pack = Literal["thorax", "head", "peripheral", "limbs", "nerves", "body", "female", "male"]
# Asset file and SHA-256 of the decoded HTTP representation, including source credits.
# Keep these pins in sync with the Devices loader in sensory-assets.js. The file name is
# read from this table, so a request never forms part of a path.
_PACKS: dict[Pack, tuple[str, str]] = {
    "nerves": ("sensory-nerves-data.js", "JpcyOmiD2bzFG/JHuPwz22PbjxrJ/4k4LISYkx2tm+M="),
    "limbs": ("sensory-limbs-data.js", "UrDKg//MtTf09Oe/6+5vqWzauLglTLplET3M9h+3HsE="),
    "peripheral": ("sensory-peripheral-data.js", "x9rU7uhwx5+geUIdrPrMiXD83pBimfx1bTchME28bQg="),
    "male": ("sensory-male-data.js", "2mQMWRddzptBNb3c4xGVAdzruoKw4xOInk6DcWLA2Qk="),
    "female": ("sensory-female-data.js", "baDrIiK4Y4y7eHpRYPM/qITNqhMOijrGphrOfqQSvXE="),
    "body": ("sensory-body-data.js", "+BP6eOM0BkXipWC2eWbnwmv3WO+yOxCz5qxTy5rsj88="),
    "thorax": ("sensory-thorax-data.js", "XpabKG5MVLAMwV4VhCVyZA84N+tVxeRSYxKakPraCTs="),
    "head": ("sensory-head-data.js", "TcgNBoe4lFyQnh7F9eD6AoqbVqKq2wk09gNBlB8N26k="),
}
_ROOT = Path(__file__).resolve().parent
_ASSETS = _ROOT / "atlas_data"
if not _ASSETS.is_dir():  # pragma: no branch - only an installed package holds atlas_data
    _ASSETS = _ROOT.parents[1] / "docs/site/js"


class ReferencePackUnavailable(RuntimeError):
    """A public reference could not be read or differs from its published representation."""


@lru_cache(maxsize=len(_PACKS))
def reference_pack(name: Pack) -> bytes:
    """Verify the exact client representation before caching a successful read.

    Failed reads stay retryable when a missing or damaged file is replaced.
    """
    filename, digest = _PACKS[name]
    try:
        payload = _encode_pack(filename)
    except (OSError, ValueError, IndexError, RecursionError) as error:
        raise ReferencePackUnavailable(name) from error
    if base64.b64encode(hashlib.sha256(payload).digest()).decode("ascii") != digest:
        raise ReferencePackUnavailable(name)
    return payload


def _encode_pack(filename: str) -> bytes:
    """Encode the public attribution and layer manifest as one JSON line before raw gzip."""
    content = (_ASSETS / filename).read_text(encoding="utf-8")
    header, data = content.split("export const layers = ", 1)
    layers, payload = data.split(";", 1)
    credit = [line[3:] for line in header.splitlines() if line.startswith("// ")]
    metadata = {"credit": credit, "layers": json.loads(layers)}
    compressed = payload.split("export const packed = '", 1)[1].split("'", 1)[0]
    return (
        json.dumps(metadata, separators=(",", ":")).encode()
        + b"\n"
        + base64.b64decode(compressed, validate=True)
    )
