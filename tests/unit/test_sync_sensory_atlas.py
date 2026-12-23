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

    scan = tmp_path / "src/components/devices/sensory-scan.js"
    assert scan.read_bytes() == SCAN.read_bytes()
    scan.write_bytes(b"stale")
    argv.append("--check")
    with pytest.raises(SystemExit):
        sync.main()
    assert scan.read_bytes() == b"stale"
    argv.pop()
    sync.main()
    assert scan.read_bytes() == SCAN.read_bytes()
    for name in ("motion", "interior", "validation", "cohort", "review"):
        source = SITE / f"{name}.html"
        assert source.read_text().count(shared_reader()) == 1
        assert app_copy(source.read_text()).encode() == (peer / source.name).read_bytes()
        assert (peer / source.name).read_text().count(APP_POLICY) == 1
        assert "script-src 'self' 'sha256-" in (peer / source.name).read_text()
