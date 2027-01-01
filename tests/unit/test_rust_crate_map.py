# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rust crate map of the manuals
"""Both manuals list every Rust crate and the crates it really uses."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = {
    "manual": (ROOT / "docs/manual/architecture/rust-crates.md", r"^\| `(fluctara-[a-z-]+)`"),
    "sphinx": (
        ROOT / "docs/sphinx/architecture/rust-crates.rst",
        r"^   \* - ``(fluctara-[a-z-]+)``",
    ),
}


def _manifests() -> dict[str, set[str]]:
    """Read each crate's direct dependencies on crates of the workspace from its manifest."""
    graph = {}
    for path in (ROOT / "fluctara-rs/crates").glob("*/Cargo.toml"):
        manifest = tomllib.loads(path.read_text(encoding="utf-8"))
        graph[manifest["package"]["name"]] = {
            name for name in manifest["dependencies"] if name.startswith("fluctara-")
        }
    return graph


def _written_graph(text: str) -> dict[str, set[str]]:
    """Read the ``crate -> crates`` lines; a line without an arrow continues the one before."""
    graph: dict[str, set[str]] = {}
    crate = ""
    for line in text.splitlines():
        if arrow := re.match(r" *(fluctara-[a-z-]+) +-> (.*)", line):
            crate = arrow[1]
            graph[crate] = set(re.findall(r"fluctara-[a-z-]+", arrow[2]))
        elif crate and re.match(r" +fluctara-", line):
            graph[crate].update(re.findall(r"fluctara-[a-z-]+", line))
        else:
            crate = ""
    return graph


@pytest.mark.parametrize("manual", PAGES)
def test_the_manual_shows_every_crate_and_its_real_dependencies(manual: str) -> None:
    """The table names each crate once and the graph repeats the manifests."""
    page, row = PAGES[manual]
    text = page.read_text(encoding="utf-8")
    manifests = _manifests()
    assert len(manifests) >= 20
    assert sorted(re.findall(row, text, re.MULTILINE)) == sorted(manifests)
    assert _written_graph(text) == manifests
