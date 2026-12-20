# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproduce the optional BodyParts3D atlas for both clients
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["numpy==2.5.5", "fast-simplification==0.1.13"]
# ///
"""Build the left peripheral layers from a BodyParts3D 4.3 art_file export.

Select the FJ IDs below together at https://lifesciencedb.jp/bp3d/?lng=en
and pass the downloaded ZIP followed by the destination JS path.
Verify the OBJ contents independently of ZIP timestamps and folder name.
"""

from __future__ import annotations

import argparse
import hashlib
import zipfile
from collections import defaultdict
from pathlib import Path

from build_sensory_thorax import encode

DIGEST = "5742aa9de816482d1e59b99b2855c4947fffcbcf25be03c70597b9338ba7713e"
LAYERS = [
    ("Left brachial plexus", "#ffec88", [4273, 4274, 4275, 4276, 4280]),
    ("Left cervical nerves", "#bdaaff", [4260, 4261, 4262, 4263, 4264, 4265, 4266, 4267]),
    (
        "Left median & digital branches",
        "#ffaf52",
        [4224, 4158, 4281, 4282, 4283, 4284, 4285, 4286, 4287],
    ),
    ("Left ulnar nerve", "#70ebff", [4258]),
    ("Left radial & digital branches", "#ff93cc", [4172, 4240, 4270, 4271, 4278]),
    ("Left axillary & musculocutaneous", "#a4ff9e", [4171, 4243, 4225]),
    ("Left thoracic nerves", "#e6bc88", [4222, 4223, 4245, 4248, 4256, 4174, 4178]),
    ("Left phrenic nerve", "#e2ff71", [4157, 4279]),
]


def build(source: Path, output: Path) -> None:
    """Keep the same thorax origin, units and winding as the base reference."""
    groups: dict[str, set[str]] = defaultdict(set)
    codes: dict[int, str] = {}
    digest = hashlib.sha256()
    with zipfile.ZipFile(source) as archive:
        for name in sorted(archive.namelist()):
            if not name.endswith(".obj"):
                continue
            data = archive.read(name)
            digest.update(data)
            stem = Path(name).stem
            fid, _, code, _ = stem.split("_", 3)
            if (
                f"# Concept ID : {code}\n".encode() not in data
                or f"# File ID : {fid}\n".encode() not in data
            ):
                raise ValueError("Unrecognised membership")
            codes[int(fid.removeprefix("FJ"))] = code
            groups[code].add(stem)
    if digest.hexdigest() != DIGEST:
        raise ValueError("Unrecognised peripheral geometry")
    layers = [
        (title, colour, list(dict.fromkeys(codes[i] for i in ids)), 0.65)
        for title, colour, ids in LAYERS
    ]
    used: set[str] = set()
    module = encode(source, groups, layers, used, "BodyParts3D 4.3 peripheral")
    if len(used) != 40:
        raise ValueError("Incomplete peripheral set")
    module = module.replace('"title":', '"group": "peripheral", "title":')
    output.write_text(
        module.replace("build_sensory_thorax.py", "build_sensory_peripheral.py"), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.source, args.output)
