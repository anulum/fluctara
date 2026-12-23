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
import hashlib
import json
import runpy
import struct
import sys
from itertools import chain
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
    assert (pack["version"], pack["width"], pack["height"], pack["pix"]) == (2, 253, 120, 0.45)
    # Pin the original index streams independently of the byte order and codec.
    expected = {
        "female": "08debfb6f1a68aeff503828f5dafadb38b706b48f141d03fbef7eebc550d9494",
        "male": "0e7816bdecd86a26e93ad2fc779bf237de41409413fe8d9324ccd33bb0b22e68",
    }
    total = 0
    for key, levels, layers, occupied in (("female", 112, 16, 289), ("male", 123, 15, 314)):
        ref = pack[key]
        assert len(ref["levels"]) == levels
        assert ref["levels"] == sorted(set(ref["levels"]))
        assert len(ref["layers"]) == layers
        planes = gzip.decompress(base64.b64decode(ref["packed"], validate=True))
        middle = len(planes) // 2
        payload = bytes(chain.from_iterable(zip(planes[:middle], planes[middle:], strict=True)))
        assert hashlib.sha256(payload).hexdigest() == expected[key]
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


def test_section_check_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use the deployed CLI and refuse a rehashed viewer with incompatible spacing."""
    from scripts import build_sensory_sections as sections

    monkeypatch.syspath_prepend(str(Path(sections.__file__).parent))
    monkeypatch.setattr(sys, "argv", ["build_sensory_sections"])
    runpy.run_path(sections.__file__, run_name="__main__")
    current = (SITE / "body.html").read_text(encoding="utf-8")
    script = current.split("<script>")[1].split("</script>")[0]
    invalid = script.replace('"pix":0.45', '"pix":4.5')
    source = tmp_path / "body.html"
    source.write_text(
        current.replace(script, invalid).replace(digest(script), digest(invalid)), encoding="utf-8"
    )
    monkeypatch.setattr(sections, "SITE", tmp_path)
    with pytest.raises(SystemExit) as error:
        sections.main()
    assert error.value.code == 2
    assert invalid in source.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="Missing section payload"):
        rebuild(current.replace("const pack=", "const other="))


@pytest.mark.parametrize("defect", ["trailing", "bounds", "empty"])
def test_section_geometry_checks_after_source_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, defect: str
) -> None:
    """A revised mesh digest cannot mask invalid geometry in an otherwise real source."""
    from scripts import build_sensory_sections as sections

    mesh = "sensory-female-data.js"
    source = (sections.MESHES / mesh).read_text(encoding="utf-8")
    packed = source.split("export const packed = '")[1].split("'")[0]
    raw = bytearray(gzip.decompress(base64.b64decode(packed)))
    layers = json.loads(source.split("export const layers = ")[1].split(";")[0])
    if defect == "trailing":
        raw.extend(b"\0\0")
        message = "Invalid reference layout"
    else:
        # Move the original heart either outside the transverse grid, or onto
        # a single plane with no triangles crossing a section.
        for i in range(layers[0]["vertices"]):
            struct.pack_into(
                "<h",
                raw,
                6 * i + (2 if defect == "empty" else 0),
                0 if defect == "empty" else 16000,
            )
        message = "No sections for heart" if defect == "empty" else "Contour outside"
    modified = base64.b64encode(gzip.compress(raw, mtime=0)).decode("ascii")
    candidate = source.replace(packed, modified).encode("utf-8")
    (tmp_path / mesh).write_bytes(candidate)
    monkeypatch.setitem(sections.PINS, "female", hashlib.sha256(candidate).hexdigest())
    with pytest.raises(ValueError, match=message):
        rebuild((SITE / "body.html").read_text(encoding="utf-8"), tmp_path)
