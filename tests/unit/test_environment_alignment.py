# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Environment alignment gate tests
"""Prove the alignment gate catches each way a repository can give two answers."""

from __future__ import annotations

from pathlib import Path

import pytest
from tools.check_environment_alignment import (
    Declaration,
    DeclarationSet,
    lock_overlap_sets,
    msrv_problems,
    python_runtime_set,
    python_tool_sets,
    report,
    rust_toolchain_set,
)


def _repo(
    root: Path,
    *,
    hook_rev: str = "v0.16.8",
    pyproject_ruff: str = "0.16.8",
    lock_ruff: str = "0.16.8",
    docker_maturin: str = "==1.16.0",
    docker_rust: str = "1.98.1",
    docker_python: str = "3.14.10",
    ci_rust: str = "1.98.1",
    ci_python: str = "3.14.10",
    host_python: str = "3.14.10",
    msrv: str = "1.85",
) -> Path:
    """Write a minimal repository whose declaration sets can be steered."""
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / "fluctara-rs").mkdir()
    (root / ".pre-commit-config.yaml").write_text(
        f"repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: {hook_rev}\n",
        encoding="utf-8",
    )
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "x"\ndependencies = []\n'
        f'# dev\n_dev = ["ruff=={pyproject_ruff}", "maturin==1.16.0"]\n',
        encoding="utf-8",
    )
    (root / "requirements/ci").mkdir(parents=True)
    (root / "requirements/ci/requirements-ci-py3.14.txt").write_text(
        f"ruff=={lock_ruff} \\\nmaturin==1.16.0 \\\n", encoding="utf-8"
    )
    (root / "Dockerfile").write_text(
        f"FROM rust:{docker_rust}-slim AS rust-builder\n"
        f"RUN pip install maturin{docker_maturin} && cargo build\n"
        f"FROM python:{docker_python}-slim\n",
        encoding="utf-8",
    )
    (root / ".github" / "workflows" / "ci.yml").write_text(
        f"jobs:\n  a:\n    steps:\n      - with:\n          toolchain: {ci_rust}\n"
        f'          python-version: "{ci_python}"\n',
        encoding="utf-8",
    )
    (root / "fluctara-rs" / "Cargo.toml").write_text(
        f'[workspace.package]\nedition = "2024"\nrust-version = "{msrv}"\n', encoding="utf-8"
    )
    (root / "deploy").mkdir()
    (root / "deploy" / "python_environment.sh").write_text(
        f'#!/usr/bin/env bash\nPRODUCTION_PYTHON="{host_python}"\n', encoding="utf-8"
    )
    return root


def test_an_aligned_repository_passes_every_set(tmp_path: Path) -> None:
    """All declarations agreeing is the only passing state."""
    root = _repo(tmp_path)
    sets = python_tool_sets(root) + [rust_toolchain_set(root), python_runtime_set(root)]

    assert all(collected.agrees for collected in sets)
    assert msrv_problems(root) == []
    assert report(sets, []) == 0


def test_the_generated_locks_are_actually_read(tmp_path: Path) -> None:
    """A gate that silently skipped the locks would miss where drift starts."""
    root = _repo(tmp_path)
    ruff = next(s for s in python_tool_sets(root) if s.tool == "ruff")

    places = {declaration.where for declaration in ruff.declarations}
    assert "requirements-ci-py3.14.txt" in places
    assert ".pre-commit-config.yaml" in places
    assert "pyproject.toml" in places


def test_a_hook_left_behind_by_a_lock_refresh_fails(tmp_path: Path) -> None:
    """The exact defect the directive was issued for."""
    root = _repo(tmp_path, hook_rev="v0.15.18")
    ruff = next(s for s in python_tool_sets(root) if s.tool == "ruff")

    assert ruff.agrees is False
    assert ruff.values == {"0.15.18", "0.16.8"}
    assert report([ruff], []) == 1


def test_an_unpinned_container_install_fails(tmp_path: Path) -> None:
    """An unpinned declaration is a second answer, not an absent one."""
    root = _repo(tmp_path, docker_maturin="")
    maturin = next(s for s in python_tool_sets(root) if s.tool == "maturin")

    assert maturin.agrees is False
    assert "unpinned" in maturin.values


def test_a_container_toolchain_behind_ci_fails(tmp_path: Path) -> None:
    """Six workflows agreeing cannot outvote the image that actually builds."""
    root = _repo(tmp_path, docker_rust="1.84")
    rust = rust_toolchain_set(root)

    assert rust.agrees is False
    assert rust.values == {"1.84", "1.98.1"}


def test_a_floating_container_python_tag_fails(tmp_path: Path) -> None:
    """A floating patch tag is not the exact interpreter CI runs."""
    root = _repo(tmp_path, docker_python="3.12")
    runtime = python_runtime_set(root)

    assert runtime.agrees is False
    assert runtime.values == {"3.12", "3.14.10"}


def test_a_production_host_on_another_python_fails(tmp_path: Path) -> None:
    """The interpreter the host installs must be the one CI runs and the image ships."""
    root = _repo(tmp_path, host_python="3.14.9")
    runtime = python_runtime_set(root)

    assert runtime.agrees is False
    assert runtime.values == {"3.14.9", "3.14.10"}
    places = {declaration.where for declaration in runtime.declarations}
    assert "deploy/python_environment.sh" in places


def test_a_base_image_below_the_declared_msrv_is_reported_separately(tmp_path: Path) -> None:
    """Comparing the two CI fields would never notice this."""
    root = _repo(tmp_path, docker_rust="1.84", ci_rust="1.84")
    rust = rust_toolchain_set(root)
    problems = msrv_problems(root)

    # The declarations agree with each other, and the build still cannot work.
    assert rust.agrees is True
    assert len(problems) == 1
    assert "below the workspace's declared rust-version 1.85" in problems[0]
    assert report([rust], problems) == 1


def test_a_workspace_without_a_declared_minimum_reports_nothing(tmp_path: Path) -> None:
    """An absent rust-version is unknown, not a violation."""
    root = _repo(tmp_path)
    (root / "fluctara-rs" / "Cargo.toml").write_text(
        '[workspace.package]\nedition = "2024"\n', encoding="utf-8"
    )
    assert msrv_problems(root) == []


def test_a_repository_without_the_rust_workspace_reports_nothing(tmp_path: Path) -> None:
    """The gate stays usable in a repository that has no Rust at all."""
    root = _repo(tmp_path)
    (root / "fluctara-rs" / "Cargo.toml").unlink()
    assert msrv_problems(root) == []


def _lock(root: Path, name: str, *pins: str) -> None:
    """Write a hash-lock-shaped file with one pin per line."""
    (root / "requirements/ci").mkdir(parents=True, exist_ok=True)
    (root / "requirements/ci" / name).write_text(
        "".join(f"{pin} \\\n    --hash=sha256:00\n" for pin in pins), encoding="utf-8"
    )


def test_two_locks_of_one_interpreter_pinning_a_package_two_ways_fail(tmp_path: Path) -> None:
    """A lock refresh that leaves a hand pin behind splits one interpreter's jobs."""
    _lock(tmp_path, "requirements-ci-browser-py3.14.txt", "playwright==1.65.2", "greenlet==3.5.6")
    _lock(tmp_path, "requirements-ci-typing-py3.14.txt", "playwright==1.64.1", "greenlet==3.5.6")

    sets = {collected.tool: collected for collected in lock_overlap_sets(tmp_path)}

    assert sets["playwright in the Python 3.14 locks"].agrees is False
    assert sets["playwright in the Python 3.14 locks"].values == {"1.64.1", "1.65.2"}
    assert sets["greenlet in the Python 3.14 locks"].agrees is True


def test_locks_of_different_interpreters_may_pin_different_versions(tmp_path: Path) -> None:
    """The matrix spans interpreters, and a wheel may only exist for some of them."""
    _lock(tmp_path, "requirements-ci-py3.14.txt", "numpy==2.3.5")
    _lock(tmp_path, "requirements-ci-py3.15.txt", "numpy==2.5.5")

    assert lock_overlap_sets(tmp_path) == []


def test_package_names_are_compared_in_normalised_form(tmp_path: Path) -> None:
    """An underscore and a hyphen name the same distribution."""
    _lock(tmp_path, "requirements-ci-py3.14.txt", "types_jsonschema==4.26.0")
    _lock(tmp_path, "requirements-ci-typing-py3.14.txt", "Types-JSONSchema==4.25.0")
    _lock(tmp_path, "requirements-ci-notes.txt", "types-jsonschema==1.0")

    (collected,) = lock_overlap_sets(tmp_path)

    assert collected.tool == "types-jsonschema in the Python 3.14 locks"
    assert {d.where for d in collected.declarations} == {
        "requirements-ci-py3.14.txt",
        "requirements-ci-typing-py3.14.txt",
    }


def test_agreeing_lock_overlaps_are_summarised_in_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Listing every shared pin would bury the one line that fails."""
    assert report([], [], 117) == 0
    assert (
        "117 packages pinned by several locks of one interpreter agree" in capsys.readouterr().out
    )


def test_an_empty_declaration_set_reports_a_dash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A set with no declarations must not print a misleading version."""
    assert report([DeclarationSet("nothing")], []) == 0
    assert "nothing: —" in capsys.readouterr().out


def test_the_live_repository_is_aligned() -> None:
    """The gate's subject is this repository, and it must pass on it."""
    from tools.check_environment_alignment import main

    assert main() == 0


def test_a_declaration_records_where_it_came_from() -> None:
    """A failure has to name the file to be actionable."""
    declaration = Declaration("pyproject.toml", "1.2.3")
    assert (declaration.where, declaration.value) == ("pyproject.toml", "1.2.3")


def test_a_repository_whose_workflows_pin_no_python_reports_the_runtime_pins(
    tmp_path: Path,
) -> None:
    """With no workflow pin, the image and the host interpreter stand alone rather than failing."""
    root = _repo(tmp_path)
    (root / ".github" / "workflows" / "ci.yml").write_text(
        "jobs:\n  a:\n    steps:\n      - with:\n          toolchain: 1.98.1\n",
        encoding="utf-8",
    )

    runtime = python_runtime_set(root)

    assert [d.where for d in runtime.declarations] == ["Dockerfile", "deploy/python_environment.sh"]
    assert runtime.agrees is True


def test_the_gate_runs_as_a_script_and_exits_zero_on_this_repository() -> None:
    """The entry point is what CI and preflight invoke, so it is exercised as one."""
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "tools/check_environment_alignment.py"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Every declaration set agrees." in result.stdout
