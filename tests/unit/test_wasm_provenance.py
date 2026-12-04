# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebAssembly provenance gate tests
"""The shipped WebAssembly engine must match the Rust sources it compiles.

The first test is the gate itself, run against this repository. The rest build small
Cargo workspaces on disk and drive the tool through its functions and its command
line, including ``rebuild`` with stand-in ``rustc`` and ``wasm-pack`` executables on
``PATH`` so the subprocess path runs for real.
"""

from __future__ import annotations

import json
import os
import runpy
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tools import wasm_provenance as wp

REPO = Path(__file__).resolve().parents[2]


def test_shipped_engine_matches_its_record() -> None:
    """The checked-in engine, its Rust inputs and the manifest agree."""

    problems = wp.check(REPO)
    assert problems == [], "\n".join(problem.render() for problem in problems)


def test_the_real_input_closure_follows_path_dependencies() -> None:
    """The engine's inputs are the wasm crates and every crate they compile, nothing else."""

    crates = wp.wasm_input_crates(REPO / "fluctara-rs")
    assert {"fluctara-wasm", "fluctara-worklet-wasm"} <= set(crates)
    assert {"fluctara-audio", "fluctara-closedloop", "fluctara-physics"} <= set(crates)
    assert "fluctara-python" not in crates
    assert "fluctara-ssgf" not in crates


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _workspace(root: Path) -> Path:
    """Build a three-crate workspace: wasm -> core (path) -> util (workspace), plus extra."""

    rust = root / "fluctara-rs"
    _write(
        rust / "Cargo.toml",
        '[workspace]\nmembers = ["crates/*"]\n\n[workspace.dependencies]\n'
        'util = { path = "crates/util" }\nserde = "1"\n',
    )
    _write(
        rust / "crates" / "fluctara-wasm" / "Cargo.toml",
        '[package]\nname = "fluctara-wasm"\n\n[dependencies]\n'
        'core = { path = "../core" }\nserde = { workspace = true }\nlog = "0.4"\n\n'
        '[dev-dependencies]\nextra = { path = "../extra" }\n',
    )
    _write(rust / "crates" / "fluctara-wasm" / "src" / "lib.rs", "pub fn engine() {}\n")
    _write(
        rust / "crates" / "fluctara-worklet-wasm" / "Cargo.toml",
        '[package]\nname = "fluctara-worklet-wasm"\n\n'
        '[dependencies]\ncore = { path = "../core" }\n',
    )
    _write(rust / "crates" / "fluctara-worklet-wasm" / "src" / "lib.rs", "pub fn worklet() {}\n")
    _write(
        rust / "crates" / "core" / "Cargo.toml",
        '[package]\nname = "core"\n\n[target.\'cfg(target_arch = "wasm32")\'.dependencies]\n'
        'renamed = { package = "util", workspace = true }\n',
    )
    _write(rust / "crates" / "core" / "src" / "lib.rs", "pub fn core() {}\n")
    _write(rust / "crates" / "core" / "tests" / "it.rs", "#[test]\nfn it() {}\n")
    _write(rust / "crates" / "core" / ".hidden", "editor state\n")
    _write(rust / "crates" / "util" / "Cargo.toml", '[package]\nname = "util"\n')
    _write(rust / "crates" / "util" / "src" / "lib.rs", "pub fn util() {}\n")
    _write(rust / "crates" / "extra" / "Cargo.toml", '[package]\nname = "extra"\n')
    _write(rust / "crates" / "extra" / "src" / "lib.rs", "pub fn extra() {}\n")
    _write(
        rust / "Cargo.lock",
        "version = 4\n\n"
        '[[package]]\nname = "fluctara-wasm"\nversion = "0.1.0"\n'
        'dependencies = ["core", "serde 1.0.0", "util"]\n\n'
        '[[package]]\nname = "fluctara-worklet-wasm"\nversion = "0.1.0"\n'
        'dependencies = ["core"]\n\n'
        '[[package]]\nname = "core"\nversion = "0.1.0"\ndependencies = ["util"]\n\n'
        '[[package]]\nname = "util"\nversion = "0.1.0"\n\n'
        '[[package]]\nname = "serde"\nversion = "1.0.0"\n'
        'source = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "aa"\n\n'
        '[[package]]\nname = "serde"\nversion = "2.0.0"\n'
        'source = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "bb"\n\n'
        '[[package]]\nname = "unrelated"\nversion = "9.9.9"\nchecksum = "cc"\n',
    )
    static = root / wp.STATIC_DIR
    for index, name in enumerate(wp.ARTEFACTS):
        _write(static / name, f"artefact {index}\n")
    return root


def _app(root: Path, repo: Path) -> Path:
    app = root / "app"
    (app / "public").mkdir(parents=True)
    (app / "config").mkdir(parents=True)
    for artefact_name, app_rel in wp.APP_BINARIES:
        (app / app_rel).write_bytes((repo / wp.STATIC_DIR / artefact_name).read_bytes())
    return app


def test_record_then_check_passes_and_names_the_closure(tmp_path: Path) -> None:
    """Recording makes check pass; the closure skips dev-dependencies and resolves renames."""

    repo = _workspace(tmp_path)
    app = _app(tmp_path, repo)
    manifest = wp.record(repo, "1.99.1", "0.15.1", app)
    assert manifest["inputs"]["crates"] == [
        "core",
        "fluctara-wasm",
        "fluctara-worklet-wasm",
        "util",
    ]
    assert manifest["toolchain"] == {"rustc": "1.99.1", "wasm_pack": "0.15.1"}
    assert wp.check(repo, app) == []
    assert json.loads((app / wp.APP_MANIFEST).read_text()) == manifest


@pytest.mark.parametrize(
    ("relative", "flagged"),
    [
        ("fluctara-rs/crates/core/src/lib.rs", True),
        ("fluctara-rs/crates/util/src/lib.rs", True),
        ("fluctara-rs/crates/fluctara-wasm/Cargo.toml", True),
        ("fluctara-rs/Cargo.toml", True),
        ("fluctara-rs/crates/core/tests/it.rs", False),
        ("fluctara-rs/crates/core/.hidden", False),
        ("fluctara-rs/crates/extra/src/lib.rs", False),
    ],
)
def test_only_compiled_inputs_ask_for_a_rebuild(
    tmp_path: Path, relative: str, flagged: bool
) -> None:
    """Editing a compiled input fails the check; tests, dot files and non-inputs do not."""

    repo = _workspace(tmp_path)
    wp.record(repo, "1.99.1", "0.15.1")
    path = repo / relative
    path.write_text(path.read_text() + "\n# edited\n" if path.suffix == ".toml" else "// edited\n")
    problems = wp.check(repo)
    assert any(p.subject == "inputs" for p in problems) is flagged
    if flagged:
        assert "rebuild" in problems[0].render()


@pytest.mark.parametrize(("package", "flagged"), [("serde 1.0.0", True), ("unrelated", False)])
def test_only_locked_packages_the_engine_reaches_count(
    tmp_path: Path, package: str, flagged: bool
) -> None:
    """A checksum change in a reachable locked package fails; an unrelated one does not."""

    repo = _workspace(tmp_path)
    wp.record(repo, "1.99.1", "0.15.1")
    lock = repo / "fluctara-rs" / "Cargo.lock"
    old = 'checksum = "aa"' if package.startswith("serde") else 'checksum = "cc"'
    lock.write_text(lock.read_text().replace(old, 'checksum = "ff"'))
    assert any(p.subject == "inputs" for p in wp.check(repo)) is flagged


def test_changed_artefacts_crates_and_app_copies_are_each_reported(tmp_path: Path) -> None:
    """A changed artefact, a new input crate, and stale app copies are separate problems."""

    repo = _workspace(tmp_path)
    app = _app(tmp_path, repo)
    wp.record(repo, "1.99.1", "0.15.1", app)
    (repo / wp.STATIC_DIR / wp.ARTEFACTS[1]).write_text("rebuilt js\n")
    manifest_path = repo / wp.STATIC_DIR / wp.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text())
    manifest["inputs"]["crates"] = ["fluctara-wasm"]
    manifest_path.write_text(json.dumps(manifest))
    (app / wp.APP_BINARY).write_text("stale binary\n")
    (app / wp.APP_WORKLET_BINARY).write_text("stale worklet binary\n")
    subjects = [p.subject for p in wp.check(repo, app)]
    assert subjects.count("inputs") == 1
    assert wp.ARTEFACTS[1] in subjects
    assert str(wp.APP_BINARY) in subjects
    assert str(wp.APP_WORKLET_BINARY) in subjects
    assert str(wp.APP_MANIFEST) in subjects
    (app / wp.APP_BINARY).unlink()
    missing = [p for p in wp.check(repo, app) if p.subject == str(wp.APP_BINARY)]
    assert "missing" in missing[0].detail


def test_worklet_binary_size_budget_is_enforced(tmp_path: Path) -> None:
    """An oversized worklet binary fails the provenance check even after recording."""

    repo = _workspace(tmp_path)
    (repo / wp.STATIC_DIR / wp.WORKLET_WASM_BINARY).write_bytes(
        b"\x00asm" + b"\x00" * wp.WORKLET_WASM_MAX_BYTES
    )
    wp.record(repo, "1.99.1", "0.15.1")
    problems = wp.check(repo)
    assert any(p.subject == wp.WORKLET_WASM_BINARY and "exceeds" in p.detail for p in problems)


def test_unreadable_inputs_raise_instead_of_passing(tmp_path: Path) -> None:
    """Missing manifests, artefacts, crates or lock entries are errors, never a pass."""

    repo = _workspace(tmp_path)
    with pytest.raises(wp.ProvenanceError, match="missing"):
        wp.check(repo)
    manifest_path = repo / wp.STATIC_DIR / wp.MANIFEST_NAME
    manifest_path.write_text("{not json")
    with pytest.raises(wp.ProvenanceError, match="not JSON"):
        wp.load_manifest(manifest_path)
    manifest_path.write_text(json.dumps({"schema": "other"}))
    with pytest.raises(wp.ProvenanceError, match="schema"):
        wp.load_manifest(manifest_path)
    (repo / wp.STATIC_DIR / wp.ARTEFACTS[2]).unlink()
    with pytest.raises(wp.ProvenanceError, match="missing artefact"):
        wp.artefact_digests(repo / wp.STATIC_DIR)
    lock = repo / "fluctara-rs" / "Cargo.lock"
    lock.write_text(lock.read_text().replace('"serde 1.0.0", "util"', '"serde", "util"'))
    with pytest.raises(wp.ProvenanceError, match="cannot resolve"):
        wp.locked_dependencies(repo / "fluctara-rs")
    (repo / "fluctara-rs" / "crates" / "util" / "Cargo.toml").unlink()
    with pytest.raises(wp.ProvenanceError, match="missing"):
        wp.wasm_input_crates(repo / "fluctara-rs")


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda m: m.update(artefacts={}), "fluctara_wasm_bg.wasm, fluctara_wasm.js"),
        (lambda m: m.update(artefacts=[]), "no complete record"),
        (
            lambda m: m["artefacts"].pop("fluctara_wasm.d.ts"),
            "no complete record for fluctara_wasm.d.ts",
        ),
        (lambda m: m["artefacts"]["fluctara_wasm.js"].update(bytes="1"), "fluctara_wasm.js"),
        (lambda m: m.pop("inputs"), "does not record its inputs"),
        (lambda m: m["inputs"].update(crates="core"), "does not record its inputs"),
        (lambda m: m.pop("toolchain"), "does not record its toolchain"),
        (lambda m: m["toolchain"].pop("wasm_pack"), "does not record its toolchain"),
    ],
)
def test_an_incomplete_manifest_fails_closed(
    tmp_path: Path, edit: Callable[[dict[str, Any]], object], message: str
) -> None:
    """A manifest that drops records is refused, even when every artefact is corrupted.

    Regression: ``check`` used to compare only the artefacts the manifest listed, so
    ``"artefacts": {}`` with all four files overwritten passed.
    """

    repo = _workspace(tmp_path)
    wp.record(repo, "1.99.1", "0.15.1")
    manifest_path = repo / wp.STATIC_DIR / wp.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text())
    edit(manifest)
    manifest_path.write_text(json.dumps(manifest))
    for name in wp.ARTEFACTS:
        (repo / wp.STATIC_DIR / name).write_bytes(b"corrupted-artefact")
    with pytest.raises(wp.ProvenanceError, match=message):
        wp.check(repo)
    assert wp.main(["check", "--repo", str(repo)]) == 2


def test_every_artefact_is_compared_even_if_only_one_changed(tmp_path: Path) -> None:
    """With a complete record, each tampered artefact is its own problem."""

    repo = _workspace(tmp_path)
    wp.record(repo, "1.99.1", "0.15.1")
    for name in wp.ARTEFACTS:
        (repo / wp.STATIC_DIR / name).write_bytes(b"corrupted-artefact")
    assert sorted(p.subject for p in wp.check(repo)) == sorted(wp.ARTEFACTS)


def _stub_tools(bin_dir: Path, artefact_source: Path | None, fail: bool = False) -> None:
    """Put stand-in ``rustc`` and ``wasm-pack`` executables in ``bin_dir``."""

    bin_dir.mkdir(parents=True, exist_ok=True)
    rustc = bin_dir / "rustc"
    rustc.write_text(
        f"#!{sys.executable}\nimport sys\n"
        "if sys.argv[1:] == ['--print', 'sysroot']:\n    print('/opt/rust')\n"
        "else:\n    print('rustc 1.99.1\\ncommit-hash: abc123\\nhost: x86_64')\n"
    )
    pack = bin_dir / "wasm-pack"
    copy = (
        "import shutil, sys, os\n"
        "out = sys.argv[sys.argv.index('--out-dir') + 1]\n"
        "crate_arg = sys.argv[2]\n"
        "os.makedirs(out, exist_ok=True)\n"
        f"src = {str(artefact_source)!r}\n"
        f"main_names = {list(wp.MAIN_ARTEFACTS)!r}\n"
        f"worklet_names = {list(wp.WORKLET_ARTEFACTS)!r}\n"
        "names = worklet_names if 'worklet' in crate_arg else main_names\n"
        "for name in names:\n"
        "    shutil.copy(os.path.join(src, name), os.path.join(out, name))\n"
        "assert os.environ['RUSTUP_TOOLCHAIN'] == '1.99.1'\n"
        "assert os.environ['CARGO_PROFILE_RELEASE_OPT_LEVEL'] == 'z'\n"
        "assert os.environ['CARGO_PROFILE_RELEASE_PANIC'] == 'abort'\n"
        f"open({str(bin_dir / 'target.txt')!r}, 'w').write(os.environ['CARGO_TARGET_DIR'])\n"
        "assert '--remap-path-prefix=/opt/rust/lib/rustlib/src/rust=/rustc/abc123' "
        "in os.environ['RUSTFLAGS']\n"
    )
    body = "import sys\nsys.stderr.write('boom')\nsys.exit(3)\n" if fail else copy
    pack.write_text(f"#!{sys.executable}\n{body}")
    for tool in (rustc, pack):
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR)


def test_command_line_record_check_and_rebuild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The CLI records, checks, and compares a rebuild's bytes with the record."""

    repo = _workspace(tmp_path)
    with pytest.raises(SystemExit) as no_args:
        wp.main(["record", "--repo", str(repo)])
    assert no_args.value.code == 2 and "needs --rustc" in capsys.readouterr().err
    assert (
        wp.main(["record", "--repo", str(repo), "--rustc", "1.99.1", "--wasm-pack", "0.15.1"]) == 0
    )
    assert "recorded" in capsys.readouterr().out
    assert wp.main(["check", "--repo", str(repo)]) == 0
    assert capsys.readouterr().out.strip() == "wasm provenance: PASS"

    path = os.environ["PATH"]
    same = tmp_path / "bin-same"
    _stub_tools(same, repo / wp.STATIC_DIR)
    monkeypatch.setenv("PATH", f"{same}{os.pathsep}{path}")
    assert wp.main(["rebuild", "--repo", str(repo)]) == 0
    assert "wasm rebuild: PASS" in capsys.readouterr().out
    workdir = tmp_path / "scratch-parent"
    workdir.mkdir()
    assert wp.main(["rebuild", "--repo", str(repo), "--workdir", str(workdir)]) == 0
    assert (same / "target.txt").read_text().startswith(str(workdir))
    assert list(workdir.iterdir()) == []
    capsys.readouterr()

    other = tmp_path / "other-artefacts"
    for name in wp.ARTEFACTS:
        _write(other / name, f"different {name}\n")
    diff = tmp_path / "bin-diff"
    _stub_tools(diff, other)
    monkeypatch.setenv("PATH", f"{diff}{os.pathsep}{path}")
    assert wp.main(["rebuild", "--repo", str(repo), "--rustc", "1.99.1"]) == 1
    assert "wasm rebuild: FAIL" in capsys.readouterr().out

    broken = tmp_path / "bin-broken"
    _stub_tools(broken, None, fail=True)
    monkeypatch.setenv("PATH", f"{broken}{os.pathsep}{path}")
    assert wp.main(["rebuild", "--repo", str(repo)]) == 2
    assert "wasm-pack failed (3)" in capsys.readouterr().err

    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert wp.main(["rebuild", "--repo", str(repo)]) == 2
    assert "wasm-pack is not on PATH" in capsys.readouterr().err

    (repo / "fluctara-rs" / "crates" / "core" / "src" / "lib.rs").write_text("pub fn moved() {}\n")
    assert wp.main(["check", "--repo", str(repo)]) == 1
    assert "Rust sources compiled into the engine changed" in capsys.readouterr().err


def test_the_script_runs_as_a_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``python tools/wasm_provenance.py`` is the documented entry point."""

    repo = _workspace(tmp_path)
    wp.record(repo, "1.99.1", "0.15.1")
    result = subprocess.run(
        [sys.executable, str(REPO / "tools" / "wasm_provenance.py"), "check", "--repo", str(repo)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0 and result.stdout.strip() == "wasm provenance: PASS"
    monkeypatch.setattr(sys, "argv", ["wasm_provenance.py", "check", "--repo", str(repo)])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(REPO / "tools" / "wasm_provenance.py"), run_name="__main__")
    assert exited.value.code == 0
