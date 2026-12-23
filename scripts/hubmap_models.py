# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Read the pinned HuBMAP reference bodies
"""Read structures from the two HuBMAP United v1.10 models in the Sensory frame.

Download both files that ``URL`` names as female.glb and male.glb. The reader accepts
only the exact releases that ``DIGESTS`` pins and the scene layout that they share: one
primitive for each mesh, tightly packed positions and triangle indices.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

DIGESTS = {
    "female": "95f0c3d2f918582608692ca1139e8bdb18c147a16470e9ee9af8b276bd77c422",
    "male": "fae3ac193835e9e24cd13a0d0f11e6788183b290b0691b9b83ec81d907d94581",
}
URL = "https://cdn.humanatlas.io/digital-objects/ref-organ/united-{sex}/v1.10/assets/3d-vh-{initial}-united.glb"
#: Moves the source origin to the chest, in centimetres. Y points to the feet, Z to the front.
ORIGINS = {"female": (0, 44, 5), "male": (0, 47, 0)}
type Points = NDArray[np.float64]
type Faces = NDArray[np.int64]


def _move(points: Points, node: dict[str, Any]) -> Points:
    """Apply the scale, rotation and translation of one scene node."""
    points = points * np.asarray(node.get("scale", 1), np.float64)
    if "rotation" in node:
        rotation = np.asarray(node["rotation"])
        x, y, z, w = rotation / np.linalg.norm(rotation)
        cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
        points = points @ (np.eye(3) + 2 * (w * cross + cross @ cross)).T
    return points + np.asarray(node.get("translation", 0), np.float64)


class ReferenceBody:
    """One verified model with its scene tree."""

    def __init__(self, path: Path, digest: str, origin: tuple[float, float, float]) -> None:
        self._raw = path.read_bytes()
        if hashlib.sha256(self._raw).hexdigest() != digest:
            raise ValueError(f"Unexpected reference model {path.name}")
        length = struct.unpack_from("<I", self._raw, 12)[0]
        self._scene: dict[str, Any] = json.loads(self._raw[20 : 20 + length])
        self._binary = 28 + length
        self._origin = origin
        self._parents: dict[int, int] = {
            child: parent
            for parent, node in enumerate(self._scene["nodes"])
            for child in node.get("children", [])
        }

    def _read(self, index: int) -> NDArray[Any]:
        """Return an accessor of three-component positions or of triangle indices."""
        accessor = self._scene["accessors"][index]
        view = self._scene["bufferViews"][accessor["bufferView"]]
        dtype = {5126: "<f4", 5123: "<u2", 5125: "<u4"}[accessor["componentType"]]
        width = 3 if accessor["type"] == "VEC3" else 1
        offset = self._binary + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        return np.frombuffer(self._raw, dtype, accessor["count"] * width, offset).reshape(-1, 3)

    def name(self, root: int) -> str:
        """Return the name of a scene node."""
        return str(self._scene["nodes"][root]["name"])

    def members(self, root: int) -> list[int]:
        """Return the nodes with a mesh at or below a scene node."""
        node = self._scene["nodes"][root]
        found = [root] if "mesh" in node else []
        for child in node.get("children", []):
            found.extend(self.members(child))
        return found

    def surface(self, node: int) -> tuple[Points, Faces]:
        """Return the vertices in centimetres and the triangles of one node with a mesh."""
        primitive = self._scene["meshes"][self._scene["nodes"][node]["mesh"]]["primitives"][0]
        points = self._read(primitive["attributes"]["POSITION"]).astype(np.float64)
        faces = self._read(primitive["indices"]).astype(np.int64)
        place: int | None = node
        while place is not None:
            points = _move(points, self._scene["nodes"][place])
            place = self._parents.get(place)
        return points * [100, -100, 100] + self._origin, faces
