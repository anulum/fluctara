# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ecosystem inventory tests
"""``ECOSYSTEM.md`` stays equal to the code, and the inventory tool says why when it is not.

The freshness test checks the repository itself. The other tests run the real
command line against a copy of the files the tool reads, changed the way a later
unit of work would change them.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# The maintenance tools live at the repository root, outside the installed
# ``fluctara`` package; ``[tool.pytest.ini_options] pythonpath`` makes it importable.
from tools import ecosystem_inventory

REPO_ROOT = Path(__file__).resolve().parents[2]


def _copy(root: Path, rel: str) -> None:
    """Copy one repository file into the fixture tree at the same relative path."""
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO_ROOT / rel, target)


@pytest.fixture
def inventory_tree(tmp_path: Path) -> Path:
    """Build a non-Git copy of exactly the files the inventory tool reads."""
    root = tmp_path / "repo"
    _copy(root, "ECOSYSTEM.md")
    _copy(root, "src/fluctara/api/v1/registry.py")
    _copy(root, "fluctara-rs/Cargo.toml")
    for manifest in (REPO_ROOT / "fluctara-rs" / "crates").glob("*/Cargo.toml"):
        _copy(root, manifest.relative_to(REPO_ROOT).as_posix())
    for workflow in (REPO_ROOT / ".github" / "workflows").glob("*.yml"):
        _copy(root, workflow.relative_to(REPO_ROOT).as_posix())
    for name in ecosystem_inventory.backend_units(REPO_ROOT):
        rel = f"src/fluctara/{name}" if name.endswith(".py") else f"src/fluctara/{name}/__init__.py"
        if (REPO_ROOT / rel).exists():
            _copy(root, rel)
        else:
            module = next((REPO_ROOT / "src" / "fluctara" / name).glob("*.py"))
            _copy(root, module.relative_to(REPO_ROOT).as_posix())
    for router in ("ws",):
        for module in (REPO_ROOT / "src" / "fluctara" / router).glob("*.py"):
            _copy(root, module.relative_to(REPO_ROOT).as_posix())
    return root


def test_ecosystem_document_matches_the_code() -> None:
    """The repository's own document is current: every table and every domain placement."""
    assert ecosystem_inventory.check(REPO_ROOT) == []


def test_the_fixture_copy_passes_the_command_line_check(
    inventory_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A faithful copy of the inputs passes ``--check`` with exit status 0 and no output."""
    assert ecosystem_inventory.main(["--check", "--root", str(inventory_tree)]) == 0
    assert capsys.readouterr().out == ""


def test_an_unplaced_package_fails_until_it_is_placed(
    inventory_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A new backend package that belongs to no domain fails the check and names itself."""
    package = inventory_tree / "src" / "fluctara" / "orbitalcalendar"
    package.mkdir()
    (package / "__init__.py").write_text('"""Orbital calendar."""\n', encoding="utf-8")

    assert ecosystem_inventory.main(["--check", "--root", str(inventory_tree)]) == 1
    assert "orbitalcalendar belongs to no domain" in capsys.readouterr().out


def test_a_vanished_package_fails_while_it_is_still_placed(
    inventory_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Removing a placed package from the tree fails the check until DOMAINS drops it too."""
    shutil.rmtree(inventory_tree / "src" / "fluctara" / "atlas")

    assert ecosystem_inventory.main(["--check", "--root", str(inventory_tree)]) == 1
    output = capsys.readouterr().out
    assert "atlas is placed in" in output
    assert "no longer exists" in output


def test_a_changed_crate_description_is_stale_until_written(
    inventory_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A new crate description makes the document stale; ``--write`` rewrites only its table."""
    manifest = inventory_tree / "fluctara-rs" / "crates" / "fluctara-evs" / "Cargo.toml"
    text = manifest.read_text(encoding="utf-8")
    old = next(line for line in text.splitlines() if line.startswith("description"))
    manifest.write_text(
        text.replace(old, 'description = "Entrainment verification score engine"'),
        encoding="utf-8",
    )
    before = (inventory_tree / "ECOSYSTEM.md").read_text(encoding="utf-8")

    assert ecosystem_inventory.main(["--check", "--root", str(inventory_tree)]) == 1
    assert "inventory is stale" in capsys.readouterr().out
    assert ecosystem_inventory.main(["--write", "--root", str(inventory_tree)]) == 0
    after = (inventory_tree / "ECOSYSTEM.md").read_text(encoding="utf-8")
    assert "| `fluctara-evs` | Entrainment verification score engine |" in after
    assert len(after.splitlines()) == len(before.splitlines())
    assert ecosystem_inventory.main(["--check", "--root", str(inventory_tree)]) == 0


def test_a_missing_marker_is_reported_and_never_invented(
    inventory_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A document without a block's markers fails, and ``--write`` does not add them."""
    document = inventory_tree / "ECOSYSTEM.md"
    text = document.read_text(encoding="utf-8")
    document.write_text(
        text.replace("<!-- ecosystem:begin crates -->", "").replace(
            "<!-- ecosystem:end crates -->", ""
        ),
        encoding="utf-8",
    )

    assert ecosystem_inventory.main(["--write", "--root", str(inventory_tree)]) == 1
    assert "lacks the <!-- ecosystem:begin crates -->" in capsys.readouterr().out
    assert "<!-- ecosystem:begin crates -->" not in document.read_text(encoding="utf-8")


def test_a_tree_without_the_backend_names_every_placed_package_missing(
    inventory_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without ``src/fluctara`` every placed package is reported as no longer existing."""
    shutil.rmtree(inventory_tree / "src" / "fluctara")
    (inventory_tree / "src" / "fluctara" / "api" / "v1").mkdir(parents=True)
    _copy(inventory_tree, "src/fluctara/api/v1/registry.py")
    for module in (REPO_ROOT / "src" / "fluctara" / "ws").glob("*.py"):
        _copy(inventory_tree, module.relative_to(REPO_ROOT).as_posix())

    assert ecosystem_inventory.main(["--check", "--root", str(inventory_tree)]) == 1
    output = capsys.readouterr().out
    placed = [name for _domain, names in ecosystem_inventory.DOMAINS for name in names]
    missing = [name for name in placed if name not in {"api", "ws"}]
    assert all(f"{name} is placed in" in output for name in missing)


def test_an_unparsable_package_docstring_is_shown_as_a_dash(inventory_tree: Path) -> None:
    """A package whose ``__init__`` cannot be parsed keeps its row, with a dash for its summary."""
    init = inventory_tree / "src" / "fluctara" / "atlas" / "__init__.py"
    init.write_text("def broken(:\n", encoding="utf-8")

    assert ecosystem_inventory.main(["--write", "--root", str(inventory_tree)]) == 0
    document = (inventory_tree / "ECOSYSTEM.md").read_text(encoding="utf-8")
    assert "| `atlas/` | — |" in document


def test_a_package_placed_in_two_domains_is_refused(
    monkeypatch: pytest.MonkeyPatch, inventory_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Placing one package in a second domain fails, naming both domains."""
    monkeypatch.setattr(
        ecosystem_inventory,
        "DOMAINS",
        (*ecosystem_inventory.DOMAINS, ("Second home", ("atlas",))),
    )

    assert ecosystem_inventory.main(["--check", "--root", str(inventory_tree)]) == 1
    output = capsys.readouterr().out
    assert "atlas is placed in both 'Learning, history and community' and 'Second home'" in output


def test_the_tool_runs_as_a_script(inventory_tree: Path) -> None:
    """The script's ``--check`` exits 0 on a current tree and 1 on a stale one."""
    script = REPO_ROOT / "tools" / "ecosystem_inventory.py"
    current = subprocess.run(
        [sys.executable, str(script), "--check", "--root", str(inventory_tree)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert (current.returncode, current.stdout) == (0, "")

    (inventory_tree / "src" / "fluctara" / "orbitalcalendar").mkdir()
    (inventory_tree / "src" / "fluctara" / "orbitalcalendar" / "__init__.py").write_text(
        "", encoding="utf-8"
    )
    stale = subprocess.run(
        [sys.executable, str(script), "--check", "--root", str(inventory_tree)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert stale.returncode == 1
    assert "orbitalcalendar belongs to no domain" in stale.stdout
