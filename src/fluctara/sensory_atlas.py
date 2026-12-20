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
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

Pack = Literal["thorax", "head", "peripheral", "limbs", "nerves", "body", "female", "male"]
_ROOT = Path(__file__).resolve().parent
_ASSETS = _ROOT / "atlas_data"
if not _ASSETS.is_dir():
    _ASSETS = _ROOT.parents[1] / "docs/site/js"


@lru_cache(maxsize=8)
def reference_pack(name: Pack) -> bytes:
    """Encode the public attribution and layer manifest as one JSON line before raw gzip."""
    content = (_ASSETS / f"sensory-{name}-data.js").read_text(encoding="utf-8")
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
