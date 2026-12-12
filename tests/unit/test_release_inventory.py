# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Release inventory consistency
"""Exercise the real Cargo workspace, Python lock and published inventory checks."""

from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest
from tools.release_inventory import inventory

ROOT = Path(__file__).resolve().parents[2]
TAG = "v" + tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]


def _copy_source(root: Path) -> Path:
    """Copy only the tracked inventory and manifest inputs for destructive controls."""
    shutil.copyfile(ROOT / "pyproject.toml", root / "pyproject.toml")
    shutil.copytree(ROOT / "docs/trust/sbom", root / "docs/trust/sbom")
    cargo = ROOT / "fluctara-rs"
    workspace = root / "fluctara-rs"
    workspace.mkdir()
    for name in ("Cargo.toml", "Cargo.lock"):
        shutil.copyfile(cargo / name, workspace / name)
    for path in cargo.glob("crates/*/Cargo.toml"):
        dest = workspace / path.relative_to(cargo)
        dest.parent.mkdir(parents=True)
        shutil.copyfile(path, dest)
    return root / "docs/trust/sbom/rust/fluctara-python.cdx.json"


def test_real_inventories_alone_cannot_pass_as_release_artifacts(tmp_path: Path) -> None:
    """Require verified packages even when every real source inventory passes."""
    with pytest.raises(ValueError, match="nonempty regular distribution"):
        inventory("api", TAG, ROOT, tmp_path)
    with pytest.raises(ValueError, match="API manifest"):
        inventory("api", "v0.2.0", ROOT, tmp_path)
    with pytest.raises(ValueError, match="Unknown release product"):
        inventory("engine", TAG, ROOT, tmp_path)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("format", "CycloneDX"),
        ("identifier", "Expected component identifier"),
        ("target", "Invalid crate target"),
        ("repeat", "Repeated component reference"),
        ("dangling", "unknown reference"),
        ("clock", "irreproducible"),
        ("empty", "Empty component inventory"),
    ],
)
def test_reject_damaged_workspace(tmp_path: Path, change: str, reason: str) -> None:
    """Ensure damaged crate evidence stops qualification before reading any package."""
    path = _copy_source(tmp_path)
    doc = json.loads(path.read_bytes())
    if change == "format":
        doc["bomFormat"] = doc["specVersion"]
    elif change == "identifier":
        doc["components"][0]["purl"] = doc["components"][1]["purl"]
    elif change == "target":
        doc["metadata"]["component"]["components"][0].pop("purl")
    elif change == "repeat":
        doc["components"].append(doc["components"][0])
    elif change == "dangling":
        doc["components"].clear()
    elif change == "clock":
        doc["metadata"]["timestamp"] = "2026-12-09T18:49:48Z"
    else:
        doc["metadata"].pop("component")
        doc["components"].clear()
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match=reason):
        inventory("api", TAG, tmp_path, tmp_path)
