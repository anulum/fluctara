# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline atlas delivery checks
"""Exercise the offline release builder with the real web atlas and a second export."""

import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

import pytest
from scripts.build_sensory_atlas import SITE, main


def test_atlas_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Build twice, verify checksum, preserve existing files and reject a stale peer."""
    output = tmp_path / "atlas.zip"
    argv = ["build_sensory_atlas.py", str(output)]
    monkeypatch.setattr(sys, "argv", argv)
    main()
    payload = output.read_bytes()
    assert capsys.readouterr().out.split()[0] == hashlib.sha256(payload).hexdigest()
    with pytest.raises(FileExistsError):
        main()
    assert output.read_bytes() == payload
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == {p.name for p in SITE.glob("*.html")}
        assert b"/devices/" not in archive.read("index.html")
        assert b'href="./review.html"' in archive.read("index.html")
        assert b'href="./index.html"' in archive.read("review.html")
    output.unlink()
    main()
    assert output.read_bytes() == payload
    output.unlink()
    peer = tmp_path / "peer"
    shutil.copytree(SITE, peer)
    argv.extend(["--app-atlas", str(peer)])
    with pytest.raises(ValueError, match="App atlas differs"):
        main()
    assert not output.exists()


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('href="./validation.html"', 'href="./missing.html"', "Unknown offline link"),
        ('href="./validation.html"', 'href="./cohort.html"', "Disconnected navigation"),
        ("<script>", "<script> ", "Stale script policy"),
        ("<style>", "<style> ", "Stale style policy"),
        ("<body>", '<body><img src="/missing.png">', "Unexpected resource"),
    ],
)
def test_damaged_atlas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, old: str, new: str, message: str
) -> None:
    """Fail the real command before writing a broken offline release."""
    source = tmp_path / "site"
    shutil.copytree(SITE, source)
    page = source / "cohort.html"
    page.write_text(page.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    output = tmp_path / "atlas.zip"
    monkeypatch.setattr("scripts.build_sensory_atlas.SITE", source)
    monkeypatch.setattr(sys, "argv", ["build_sensory_atlas.py", str(output)])
    with pytest.raises(ValueError, match=message):
        main()
    assert not output.exists()
