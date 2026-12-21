# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The licence metadata check accepts conforming archives and names each fault
"""Build real wheel and source archives and hold them to the PEP 639 licence check."""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest
from tools.check_distribution_licences import main, problems

GOOD = (
    "Metadata-Version: 2.4\nName: demo\nVersion: 1.0\n"
    "License-Expression: AGPL-3.0-or-later\nLicense-File: LICENSE\n\n"
)


def _wheel(path: Path, metadata: str, licences: tuple[str, ...] = ("LICENSE",)) -> Path:
    """Write a wheel with the given metadata and licence files."""
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr("demo-1.0.dist-info/METADATA", metadata)
        for name in licences:
            wheel.writestr(f"demo-1.0.dist-info/licenses/{name}", "licence text\n")
    return path


def _sdist(path: Path, metadata: str, licences: tuple[str, ...] = ("LICENSE",)) -> Path:
    """Write a source distribution with the given metadata and licence files."""
    with tarfile.open(path, "w:gz") as sdist:
        for name, text in (("PKG-INFO", metadata), *((n, "licence text\n") for n in licences)):
            data = text.encode()
            member = tarfile.TarInfo(f"demo-1.0/{name}")
            member.size = len(data)
            sdist.addfile(member, io.BytesIO(data))
    return path


def test_conforming_wheel_and_sdist_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both archive kinds pass, and the command reports them."""
    wheel = _wheel(tmp_path / "demo-1.0-py3-none-any.whl", GOOD)
    sdist = _sdist(tmp_path / "demo-1.0.tar.gz", GOOD)
    assert problems(wheel) == []
    assert problems(sdist) == []
    assert main([str(wheel), str(sdist)]) == 0
    assert "2 distributions conform" in capsys.readouterr().out


@pytest.mark.parametrize("build", [_wheel, _sdist])
def test_each_fault_is_named(tmp_path: Path, build: object) -> None:
    """An old metadata version, a wrong or missing expression and absent files are refused."""
    assert callable(build)
    suffix = ".whl" if build is _wheel else ".tar.gz"
    cases = {
        "below 2.4": GOOD.replace("2.4", "2.3"),
        "is not ['AGPL-3.0-or-later']": GOOD.replace("AGPL-3.0-or-later", "MIT"),
        "no License-File": GOOD.replace("License-File: LICENSE\n", ""),
    }
    for index, (message, metadata) in enumerate(cases.items()):
        found = problems(build(tmp_path / f"case{index}{suffix}", metadata))
        assert any(message in item for item in found), (message, found)
    missing = problems(build(tmp_path / f"missing{suffix}", GOOD, ()))
    assert missing == [f"missing{suffix}: License-File LICENSE is missing from the archive"]


def test_unreadable_archives_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file of another kind or a broken archive is reported, not skipped."""
    other = tmp_path / "demo.zip"
    other.write_bytes(b"x")
    broken = tmp_path / "broken.whl"
    broken.write_bytes(b"not a zip")
    assert problems(other) == ["demo.zip: not a wheel or a .tar.gz source distribution"]
    assert problems(broken) != []
    assert main([str(other)]) == 1
    assert "not a wheel" in capsys.readouterr().err
