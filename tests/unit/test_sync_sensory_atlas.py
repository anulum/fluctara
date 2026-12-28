# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check standalone and Devices viewer synchronisation
"""Verify the read-only and writing modes on actual Atlas pages."""

import re
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import build_sensory_review
from scripts import sync_sensory_atlas as sync
from scripts.build_sensory_atlas import APP_POLICY, SITE, app_copy
from scripts.build_sensory_review import SCAN, shared_reader


def test_sync_readonly_and_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both scripts start by path; a missing or stale peer is refused without an edit."""
    argv = ["sync_sensory_atlas", "--check"]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.syspath_prepend(str(Path(sync.__file__).parent))
    for script in (sync.__file__, build_sensory_review.__file__):
        runpy.run_path(script, run_name="__main__")
    peer = tmp_path / "public/human-holonomic-atlas"
    peer.mkdir(parents=True)
    shutil.copytree(SITE, tmp_path / "standalone")
    monkeypatch.setattr(sync, "SITE", tmp_path / "standalone")
    argv.extend(["--app", str(tmp_path)])
    with pytest.raises(SystemExit) as error:
        sync.main()
    assert error.value.code == 2
    assert not list(peer.iterdir())
    argv.remove("--check")
    sync.main()
    argv.append("--check")
    sync.main()
    # The application serves its exported page at this address only, without a final slash.
    overview = (peer / "index.html").read_text(encoding="utf-8")
    assert re.findall(r'href="(/[^"]*)"', overview) == ["/devices"]
    body = peer / "body.html"
    original = body.read_bytes()
    # The copy that a reader saves needs the full address of the 3D body.
    assert (SITE / "body.html").read_text().count('href="https://fluctara.com/sensory/"') == 1
    assert original.count(b'href="/devices"') == 1
    assert b"fluctara.com/sensory" not in original
    body.write_bytes(original + b"\n")
    with pytest.raises(SystemExit):
        sync.main()
    assert body.read_bytes() == original + b"\n"
    argv.pop()
    sync.main()
    assert body.read_bytes() == original
    for filename in ("calibration-v1.json", "calibration-v1.json.license"):
        path = tmp_path / "tests/fixtures/sensory" / filename
        source = Path(__file__).resolve().parents[2] / path.relative_to(tmp_path)
        assert path.read_bytes() == source.read_bytes()
        damaged = source.read_bytes().replace(b"\n", b"\r\n")
        path.write_bytes(damaged)
        argv.append("--check")
        with pytest.raises(SystemExit):
            sync.main()
        assert path.read_bytes() == damaged
        argv.pop()
        sync.main()
        assert path.read_bytes() == source.read_bytes()

    for name in ("sensory-scan.js", "sensory-surface.js", "sensory-density.js"):
        module = tmp_path / "src/components/devices" / name
        original_module = (SCAN.parent / name).read_bytes()
        assert module.read_bytes() == original_module
        module.write_bytes(b"stale")
        argv.append("--check")
        with pytest.raises(SystemExit) as failure:
            sync.main()
        assert failure.value.code == 2
        assert module.read_bytes() == b"stale"
        argv.pop()
        sync.main()
        assert module.read_bytes() == original_module
        module.unlink()
        argv.append("--check")
        with pytest.raises(SystemExit) as missing:
            sync.main()
        assert missing.value.code == 2
        assert not module.exists()
        argv.pop()
        sync.main()
        assert module.read_bytes() == original_module
    for name in ("motion", "interior", "validation", "cohort", "review"):
        source = SITE / f"{name}.html"
        assert source.read_text().count(shared_reader()) == 1
        assert app_copy(source.read_text()).encode() == (peer / source.name).read_bytes()
        assert (peer / source.name).read_text().count(APP_POLICY) == 1
        assert "script-src 'self' 'sha256-" in (peer / source.name).read_text()


def test_missing_atlas_source_leaves_existing_copies_intact(tmp_path: Path) -> None:
    """Leave stale pages and modules untouched if a source layer is missing."""
    source = Path(sync.__file__).resolve().parent
    scripts = tmp_path / "scripts"
    shutil.copytree(SITE, scripts / "atlas")
    for name in (
        "sync_sensory_atlas.py",
        "atlas_sections.py",
        "build_atlas_figure.py",
        "build_sensory_atlas.py",
        "build_sensory_review.py",
        "generated_header.py",
        "sensory_review.html",
        "sensory_surface_map.html",
    ):
        shutil.copyfile(source / name, scripts / name)
    layers = tmp_path / "docs/site/js"
    layers.mkdir(parents=True)
    for name in ("sensory-scan.js", "sensory-surface.js", "sensory-density.js"):
        shutil.copyfile(SCAN.parent / name, layers / name)
    fixture = Path("tests/fixtures/sensory/calibration-v1.json")
    (tmp_path / fixture.parent).mkdir(parents=True)
    for path in (fixture, fixture.with_suffix(".json.license")):
        shutil.copyfile(source.parent / path, tmp_path / path)

    app = tmp_path / "app"
    peer = app / "public/human-holonomic-atlas"
    peer.mkdir(parents=True)
    command = [sys.executable, "-B", str(scripts / "sync_sensory_atlas.py"), "--app", str(app)]
    subprocess.run(command, check=True, timeout=300)
    body = peer / "body.html"
    scan = app / "src/components/devices/sensory-scan.js"
    pages = {file: file.read_bytes() for file in (body, scan)}
    for file, content in pages.items():
        file.write_bytes(content + b"\n")

    layer = layers / "sensory-density.js"
    layer.unlink()
    result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=300)
    assert result.returncode == 1
    assert "FileNotFoundError" in result.stderr and layer.name in result.stderr
    for file, content in pages.items():
        assert file.read_bytes() == content + b"\n"
    shutil.copyfile(SCAN.parent / layer.name, layer)
    subprocess.run(command, check=True, timeout=300)
    for file, content in pages.items():
        assert file.read_bytes() == content
