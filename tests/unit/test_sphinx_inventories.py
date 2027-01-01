# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline reference builds and inventory renewal
"""Exercise the inventory configuration against real project inventories."""

from __future__ import annotations

import runpy
import shutil
import sys
from pathlib import Path

import pytest
from tools.sphinx_inventories import install_inventories, intersphinx_mapping

INVENTORIES = Path(__file__).resolve().parents[2] / "docs/sphinx/_intersphinx"


def test_mapping_uses_local_files_and_keeps_publishers_as_link_targets() -> None:
    """No inventory lookup needs the network. Readers still follow the original links."""
    targets = {
        "python": "https://docs.python.org/3",
        "numpy": "https://numpy.org/doc/stable/",
        "fastapi": "https://fastapi.tiangolo.com/",
        "sqlalchemy": "https://docs.sqlalchemy.org/en/20/",
    }
    original_path = sys.path.copy()
    try:
        mapping = runpy.run_path(str(INVENTORIES.parent / "conf.py"))["intersphinx_mapping"]
    finally:
        sys.path[:] = original_path
    assert mapping.keys() == targets.keys()
    for name, (base, inventory) in mapping.items():
        assert base == targets[name]
        assert Path(inventory).samefile(INVENTORIES / f"{name}.inv")


def test_incomplete_manifest_cannot_silently_drop_an_inventory(tmp_path: Path) -> None:
    """Deleting a digest must fail even if the remaining files match."""
    directory = shutil.copytree(INVENTORIES, tmp_path / "current")
    manifest = directory / "SHA256SUMS"
    manifest.write_bytes(manifest.read_bytes().split(b"\n", 1)[1])
    with pytest.raises(ValueError, match="checksums"):
        intersphinx_mapping(directory)


def test_missing_inventory_has_no_download_fallback(tmp_path: Path) -> None:
    """An incomplete checkout reports the missing path."""
    directory = shutil.copytree(INVENTORIES, tmp_path / "current")
    (directory / "numpy.inv").unlink()
    with pytest.raises(FileNotFoundError, match="numpy.inv"):
        intersphinx_mapping(directory)


def test_refresh_restores_damaged_file_and_recalculates_digests(tmp_path: Path) -> None:
    """A fresh set restores the checked-in map even if the old manifest was lost."""
    directory = shutil.copytree(INVENTORIES, tmp_path / "current")
    path = directory / "python.inv"
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(ValueError, match="checksums"):
        intersphinx_mapping(directory)
    (directory / "SHA256SUMS").unlink()
    download = shutil.copytree(INVENTORIES, tmp_path / "download")
    (download / "SHA256SUMS").unlink()
    install_inventories(download, directory)
    assert intersphinx_mapping(directory)["python"][1] == str(path)
    for original in INVENTORIES.iterdir():
        assert (directory / original.name).read_bytes() == original.read_bytes()


@pytest.mark.parametrize("damage", ["project", "version", "truncated", "trailing", "body"])
def test_failed_renewal_preserves_previous_set(tmp_path: Path, damage: str) -> None:
    """A bad final download must leave even the first inventory untouched."""
    directory = shutil.copytree(INVENTORIES, tmp_path / "current")
    download = shutil.copytree(INVENTORIES, tmp_path / "download")
    first = download / "fastapi.inv"
    first.write_bytes(first.read_bytes().replace(b"# Version: ", b"# Version: next ", 1))
    last = download / "sqlalchemy.inv"
    data = last.read_bytes()
    head = data.split(b"\n", 4)
    different_body = (download / "numpy.inv").read_bytes().split(b"\n", 4)[4]
    variants = {
        "project": (download / "python.inv").read_bytes(),
        "version": b"\n".join([head[0], head[1], b"# Version: ", *head[3:]]),
        "truncated": data[:-1],
        "trailing": data + b"trailing",
        "body": b"\n".join([*head[:4], different_body]),
    }
    last.write_bytes(variants[damage])
    with pytest.raises(ValueError, match="sqlalchemy.inv"):
        install_inventories(download, directory)
    for original in INVENTORIES.iterdir():
        assert (directory / original.name).read_bytes() == original.read_bytes()
