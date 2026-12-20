# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test the review document builder
"""Exercise the isolated review generator on both source and Devices targets."""

import runpy
import shutil
import sys
from pathlib import Path

import pytest
from scripts import build_sensory_review as review


def test_review_build_and_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check the shipped file without writes and recover a damaged app copy."""
    monkeypatch.setattr(sys, "argv", ["build_sensory_review", "--check"])
    runpy.run_path(review.__file__, run_name="__main__")
    source = tmp_path / "scripts"
    shutil.copytree(review.HERE / "atlas", source / "atlas")
    for name in ("sensory_surface_map.html", "sensory_review.html"):
        shutil.copyfile(review.HERE / name, source / name)
    monkeypatch.setattr(review, "HERE", source)
    argv = ["build_sensory_review", "--app", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    target = tmp_path / "public" / review.ROUTE
    target.parent.mkdir(parents=True)
    review.main()
    expected = (source / "atlas/review.html").read_bytes()
    assert target.read_bytes() == expected
    argv.append("--check")
    review.main()
    target.write_bytes(b"stale")
    with pytest.raises(SystemExit) as status:
        review.main()
    assert status.value.code == 2
    assert target.read_bytes() == b"stale"
    argv.remove("--check")
    review.main()
    assert target.read_bytes() == expected
    monkeypatch.setattr(sys, "argv", ["build_sensory_review"])
    review.main()
    theme = source / "atlas/atlas.css"
    theme.write_text(theme.read_text(encoding="utf-8") + review.MARKER, encoding="utf-8")
    with pytest.raises(ValueError, match="Expected one shared atlas theme"):
        review.main()
    renderer = source / "sensory_surface_map.html"
    renderer.write_text(
        renderer.read_text(encoding="utf-8").replace("// Shared renderer", ""), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Review template changed"):
        review.main()
    assert (source / "atlas/review.html").read_bytes() == expected
