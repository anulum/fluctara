# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Verify HuBMAP section reconstruction
"""Prove the mesh-to-section path against the delivered viewer."""

import base64
import gzip
import json
import struct
import sys
from pathlib import Path

import pytest
from scripts.build_sensory_atlas import SITE, digest
from scripts.build_sensory_sections import main, rebuild


def test_replay_both_references(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recreate the browser-ready file and read every contour independently."""
    output = tmp_path / "body.html"
    monkeypatch.setattr(sys, "argv", ["build_sensory_sections.py", "--output", str(output)])
    main()
    assert output.read_bytes() == (SITE / "body.html").read_bytes()
    page = output.read_text(encoding="utf-8")
    pack = json.loads(page.split("const pack=")[1].split(";")[0])
    assert (pack["width"], pack["height"], pack["pix"]) == (253, 120, 0.45)
    total = 0
    for key, levels, layers, occupied in (("female", 112, 16, 289), ("male", 123, 15, 314)):
        ref = pack[key]
        assert len(ref["levels"]) == levels
        assert ref["levels"] == sorted(set(ref["levels"]))
        assert len(ref["layers"]) == layers
        payload = gzip.decompress(base64.b64decode(ref["packed"], validate=True))
        stream = iter(struct.iter_unpack("<H", payload))
        count = 0
        for _ in ref["layers"]:
            for _level in ref["levels"]:
                length = next(stream)[0]
                count += bool(length)
                total += length
                index = 0
                for pos in range(length):
                    delta = next(stream)[0]
                    assert pos == 0 or delta > 0
                    index += delta
                    assert index < pack["width"] * pack["height"]
        assert count == occupied
        assert next(stream, None) is None
    assert total == 91178


def test_reconstruction_replaces_even_a_rehashed_payload() -> None:
    """Check the mesh is authoritative when the viewer contains a different valid script."""
    original = (SITE / "body.html").read_text(encoding="utf-8")
    script = original.split("<script>")[1].split("</script>")[0]
    altered = script.replace('"pix":0.45', '"pix":0.55')
    assert altered != script
    stale = original.replace(script, altered).replace(digest(script), digest(altered))
    assert rebuild(stale) == original


def test_unknown_mesh_is_rejected(tmp_path: Path) -> None:
    """Do not parse an unrecognised geometry payload."""
    (tmp_path / "sensory-female-data.js").write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="Unrecognised reference mesh"):
        rebuild((SITE / "body.html").read_text(encoding="utf-8"), tmp_path)
