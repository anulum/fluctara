# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rust SBOM Generator and Drift Gate Tests
"""The committed Rust SBOMs are current and path-neutral; the tool refuses drift."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
import tools.rust_sbom as rust_sbom
from tools.rust_sbom import (
    CARGO_CYCLONEDX_VERSION,
    NEUTRAL_WORKSPACE_URI,
    RustSbomReport,
    check_rust_sboms,
    generate_rust_sboms,
    main,
    normalise,
    workspace_members,
)

SCRIPT = Path(__file__).parents[2] / "tools/rust_sbom.py"


def _workspace(root: Path, crates: tuple[str, ...] = ("alpha", "beta")) -> Path:
    workspace = root / "fluctara-rs"
    members = ", ".join(f'"crates/{name}"' for name in crates)
    (root / "docs/trust/sbom/rust").mkdir(parents=True)
    workspace.mkdir()
    (workspace / "Cargo.toml").write_text(f"[workspace]\nmembers = [{members}]\n")
    lock = ["version = 4"]
    for name in crates:
        directory = workspace / "crates" / name
        directory.mkdir(parents=True)
        (directory / "Cargo.toml").write_text(
            f'[package]\nname = "{name}"\nversion = "0.1.0"\n\n[dependencies]\nserde = "1"\n'
        )
        lock.append(f'[[package]]\nname = "{name}"\nversion = "0.1.0"')
    lock.append('[[package]]\nname = "serde"\nversion = "1.0.0"')
    (workspace / "Cargo.lock").write_text("\n\n".join(lock) + "\n")
    return workspace


def _sbom(name: str, uri: str = NEUTRAL_WORKSPACE_URI, version: str = "1.0.0") -> dict[str, Any]:
    crate = f"{uri}/crates/{name}#0.1.0"
    serde = f"registry+https://github.com/rust-lang/crates.io-index#serde@{version}"
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.3",
        "version": 1,
        "metadata": {
            "tools": [{"vendor": "CycloneDX", "name": "cargo-cyclonedx", "version": "0.5.10"}],
            "component": {"name": name, "version": "0.1.0", "bom-ref": crate},
        },
        "components": [{"name": "serde", "version": version, "bom-ref": serde, "components": []}],
        "dependencies": [{"ref": crate, "dependsOn": [serde]}],
    }


def _commit(root: Path, name: str, document: Any) -> None:
    path = root / "docs/trust/sbom/rust" / f"{name}.cdx.json"
    path.write_text(document if isinstance(document, str) else json.dumps(document))


def test_committed_rust_sboms_are_current_path_neutral_and_complete() -> None:
    """The repository's SBOMs match Cargo.lock, cover every member and leak no path."""

    report = check_rust_sboms()
    assert report.errors == ()
    assert report.crates == 20
    assert report.components > 0


def test_valid_fixture_passes_the_check_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A complete path-neutral fixture is valid and the command says so."""

    _workspace(tmp_path)
    for name in ("alpha", "beta"):
        _commit(tmp_path, name, _sbom(name))
    assert main(["--root", str(tmp_path), "check"]) == 0
    assert capsys.readouterr().out == "Rust SBOMs valid: 2 crates, 2 components\n"


def test_check_reports_every_violation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Paths, run identity, generator, crate identity, drift and coverage are all refused."""

    _workspace(tmp_path, ("alpha", "beta", "gamma", "delta"))
    leaky = _sbom("alpha", uri="path+file:///home/someone/fluctara-rs", version="0.9.0")
    leaky["serialNumber"] = "urn:uuid:00000000-0000-0000-0000-000000000000"
    leaky["metadata"]["timestamp"] = "2026-11-18T00:00:00Z"
    leaky["metadata"]["tools"][0]["version"] = "0.5.8"
    leaky["metadata"]["component"]["name"] = "other"
    _commit(tmp_path, "alpha", leaky)
    _commit(tmp_path, "beta", "{not json")
    _commit(tmp_path, "gamma", [])
    _commit(tmp_path, "omega", _sbom("omega"))
    report = check_rust_sboms(tmp_path)
    assert report.errors == (
        "omega: SBOM for a crate outside the workspace",
        "alpha: serialNumber makes the SBOM irreproducible",
        "alpha: metadata.timestamp makes the SBOM irreproducible",
        f"alpha: generator must be cargo-cyclonedx {CARGO_CYCLONEDX_VERSION}",
        "alpha: metadata.component does not describe crate alpha",
        "alpha: absolute path published in 1 value(s): "
        "path+file:///home/someone/fluctara-rs/crates/alpha#0.1.0",
        "alpha: serde 0.9.0 is not in Cargo.lock",
        "beta: invalid JSON (Expecting property name enclosed in double quotes)",
        "gamma: the SBOM is not a JSON object",
        "delta: SBOM missing for workspace member",
    )
    assert (report.crates, report.components) == (4, 1)
    assert main(["--root", str(tmp_path), "check"]) == 1
    printed = capsys.readouterr().out.splitlines()
    assert printed == [f"Rust SBOM error: {error}" for error in report.errors]


_DECLARED = """
[package]
name = "alpha"
version = "0.1.0"

[dependencies]
serde = "1"
beta = { workspace = true }
plain = { workspace = true }
short = { package = "long-name", version = "1" }
extra = { version = "1", optional = true }

[build-dependencies]
builder = "1"

[dev-dependencies]
checker = "1"

[target.'cfg(windows)'.dependencies]
platform = "1"
"""


@pytest.mark.parametrize(
    ("listed", "errors"),
    [
        pytest.param(["beta-package", "plain", "long-name", "builder"], (), id="always-needed"),
        pytest.param(
            ["beta-package", "plain", "long-name", "builder", "extra", "platform"],
            (),
            id="optional-and-platform",
        ),
        pytest.param(
            ["plain", "long-name"],
            (
                "alpha: alpha needs beta-package, which the SBOM does not list for it",
                "alpha: alpha needs builder, which the SBOM does not list for it",
            ),
            id="missing",
        ),
        pytest.param(
            ["beta-package", "plain", "long-name", "builder", "checker"],
            ("alpha: alpha does not declare checker, which the SBOM lists for it",),
            id="not-declared",
        ),
    ],
)
def test_check_compares_the_listed_dependencies_with_the_manifest(
    tmp_path: Path, listed: list[str], errors: tuple[str, ...]
) -> None:
    """A list that a changed manifest left behind is refused by crate and package."""
    workspace = _workspace(tmp_path, ("alpha",))
    (workspace / "crates/alpha/Cargo.toml").write_text(_DECLARED)
    with (workspace / "Cargo.toml").open("a") as manifest:
        manifest.write(
            '\n[workspace.dependencies]\nplain = "1"\n'
            'beta = { package = "beta-package", version = "1" }\n'
        )
    document = _sbom("alpha")
    with (workspace / "Cargo.lock").open("a") as lock:
        for name in listed:
            lock.write(f'\n[[package]]\nname = "{name}"\nversion = "1.0.0"\n')
            document["components"].append({"name": name, "version": "1.0.0", "bom-ref": name})
            document["dependencies"][0]["dependsOn"].append(name)
    _commit(tmp_path, "alpha", document)
    assert check_rust_sboms(tmp_path).errors == errors


def test_check_refuses_a_workspace_crate_without_its_dependencies(tmp_path: Path) -> None:
    """A workspace crate that another crate uses is compared with its own manifest too."""
    workspace = _workspace(tmp_path)
    with (workspace / "crates/alpha/Cargo.toml").open("a") as manifest:
        manifest.write('beta = { path = "../beta" }\n')
    document = _sbom("alpha")
    beta = f"{NEUTRAL_WORKSPACE_URI}/crates/beta#0.1.0"
    document["components"].append({"name": "beta", "version": "0.1.0", "bom-ref": beta})
    document["dependencies"][0]["dependsOn"].append(beta)
    _commit(tmp_path, "alpha", document)
    _commit(tmp_path, "beta", _sbom("beta"))
    assert check_rust_sboms(tmp_path).errors == (
        "alpha: beta needs serde, which the SBOM does not list for it",
    )


def test_normalise_neutralises_the_checkout_and_drops_run_identity(tmp_path: Path) -> None:
    """Every nested checkout reference is rewritten; other values are kept."""

    workspace = tmp_path / "fluctara-rs"
    prefix = f"path+file://{workspace.resolve().as_posix()}"
    document: dict[str, Any] = {
        "serialNumber": "urn:uuid:1",
        "version": 1,
        "metadata": {"timestamp": "now", "component": {"bom-ref": f"{prefix}/crates/a#0.1.0"}},
        "dependencies": [{"ref": f"{prefix}/crates/a#0.1.0", "dependsOn": [f"{prefix}/x"]}],
    }
    assert normalise(document, workspace) == {
        "version": 1,
        "metadata": {"component": {"bom-ref": f"{NEUTRAL_WORKSPACE_URI}/crates/a#0.1.0"}},
        "dependencies": [
            {
                "ref": f"{NEUTRAL_WORKSPACE_URI}/crates/a#0.1.0",
                "dependsOn": [f"{NEUTRAL_WORKSPACE_URI}/x"],
            }
        ],
    }
    assert document["metadata"]["timestamp"] == "now"
    assert normalise({"bomFormat": "CycloneDX"}, workspace) == {"bomFormat": "CycloneDX"}


def test_generation_runs_the_pinned_generator_and_publishes_neutral_sboms(
    tmp_path: Path,
) -> None:
    """Generation checks the version, runs once, normalises and removes crate outputs."""

    workspace = _workspace(tmp_path).resolve()
    calls: list[tuple[list[str], Path]] = []

    def runner(command: list[str], cwd: Path) -> str:
        calls.append((command, cwd))
        if command[-1] == "--version":
            return f"cargo-cyclonedx-cyclonedx {CARGO_CYCLONEDX_VERSION}\n"
        for name, directory in workspace_members(cwd).items():
            raw = _sbom(name, uri=f"path+file://{cwd.as_posix()}")
            raw["serialNumber"] = "urn:uuid:random"
            raw["metadata"]["timestamp"] = "2026-11-18T08:00:00Z"
            (directory / f"{name}.cdx.json").write_text(json.dumps(raw))
        return ""

    report = generate_rust_sboms(tmp_path, runner)
    assert report == RustSbomReport((), 2, 2)
    assert calls == [
        (["cargo", "cyclonedx", "--version"], workspace),
        (["cargo", "cyclonedx", "-f", "json"], workspace),
    ]
    for name in ("alpha", "beta"):
        assert not (workspace / "crates" / name / f"{name}.cdx.json").exists()
        published = tmp_path / "docs/trust/sbom/rust" / f"{name}.cdx.json"
        assert json.loads(published.read_text()) == _sbom(name)
        assert published.read_text().endswith("}\n")


@pytest.mark.parametrize("report", ["cargo-cyclonedx 0.6.0", "no version here"])
def test_generation_refuses_another_generator_version(tmp_path: Path, report: str) -> None:
    """Only the pinned cargo-cyclonedx may write the committed SBOMs."""

    _workspace(tmp_path)
    with pytest.raises(RuntimeError, match=f"must report {CARGO_CYCLONEDX_VERSION}"):
        generate_rust_sboms(tmp_path, lambda command, cwd: report)


def test_generation_refuses_a_member_without_output(tmp_path: Path) -> None:
    """A member the generator skipped is an error, not a silently kept old SBOM."""

    _workspace(tmp_path)

    def runner(command: list[str], cwd: Path) -> str:
        return f"cargo-cyclonedx {CARGO_CYCLONEDX_VERSION}" if command[-1] == "--version" else ""

    with pytest.raises(RuntimeError, match="wrote no SBOM for alpha"):
        generate_rust_sboms(tmp_path, runner)


def test_command_runner_returns_output_and_reports_failures(tmp_path: Path) -> None:
    """The real runner returns stdout and turns a failure into its stderr or stdout."""

    run = rust_sbom._run
    assert run([sys.executable, "-c", "print('ok')"], tmp_path) == "ok\n"
    with pytest.raises(RuntimeError, match="generator command failed: on stderr"):
        run(
            [sys.executable, "-c", "import sys; sys.stderr.write('on stderr'); sys.exit(3)"],
            tmp_path,
        )
    with pytest.raises(RuntimeError, match="generator command failed: on stdout"):
        run([sys.executable, "-c", "print('on stdout'); raise SystemExit(4)"], tmp_path)


def test_generate_command_reports_success_and_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command prints the generated count, or the generator error with exit 1."""

    monkeypatch.setattr(rust_sbom, "generate_rust_sboms", lambda root: RustSbomReport((), 3, 7))
    assert main(["--root", str(tmp_path), "generate"]) == 0
    assert capsys.readouterr().out == "Rust SBOMs valid: 3 crates, 7 components\n"

    def fail(root: Path) -> RustSbomReport:
        raise RuntimeError("generator command failed: offline")

    monkeypatch.setattr(rust_sbom, "generate_rust_sboms", fail)
    assert main(["--root", str(tmp_path), "generate"]) == 1
    assert capsys.readouterr().out == "Rust SBOM error: generator command failed: offline\n"


def test_script_entrypoint_runs_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The script propagates the check's exit code."""

    _workspace(tmp_path)
    for name in ("alpha", "beta"):
        _commit(tmp_path, name, _sbom(name))
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--root", str(tmp_path), "check"])
    with pytest.raises(SystemExit, match="0"):
        runpy.run_path(str(SCRIPT), run_name="__main__")
