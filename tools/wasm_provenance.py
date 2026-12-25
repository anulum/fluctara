# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provenance gate for the shipped WebAssembly engine
"""Keep the shipped WebAssembly engine tied to the Rust sources it was built from.

The browser engine under ``src/fluctara/static/wasm/`` (and its copy in the app's
``public/``) is a build product checked into the repository. Nothing rebuilt it when
the Rust crates it compiles changed, so it could silently fall behind them. This
tool records, in ``src/fluctara/static/wasm/PROVENANCE.json``:

* the digest of every shipped artefact;
* a fingerprint of every Rust input the ``fluctara-wasm`` crate compiles, found by
  following its path dependencies through the workspace;
* the toolchain the artefacts were built with.

``check`` fails when an artefact or an input no longer matches the record, which is
cheap enough for every test run. ``rebuild`` runs the documented recipe in a fresh
target directory and compares the bytes it produces with the shipped artefacts.
``record`` writes the manifest after a rebuild, and the app's copy when asked.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = "fluctara.wasm-provenance.v1"
WASM_CRATE = "fluctara-wasm"
WORKLET_WASM_CRATE = "fluctara-worklet-wasm"
WASM_CRATES = (WASM_CRATE, WORKLET_WASM_CRATE)
WORKLET_WASM_BINARY = "fluctara_worklet_wasm_bg.wasm"
WORKLET_WASM_MAX_BYTES = 120_000
RUST_ROOT = Path("fluctara-rs")
STATIC_DIR = Path("src/fluctara/static/wasm")
MANIFEST_NAME = "PROVENANCE.json"
APP_MANIFEST = Path("config/wasm-provenance.json")
APP_BINARY = Path("public/fluctara_wasm_bg.wasm")
APP_WORKLET_BINARY = Path("public/fluctara_worklet_wasm_bg.wasm")
APP_BINARIES = (
    ("fluctara_wasm_bg.wasm", APP_BINARY),
    (WORKLET_WASM_BINARY, APP_WORKLET_BINARY),
)
MAIN_ARTEFACTS = (
    "fluctara_wasm_bg.wasm",
    "fluctara_wasm.js",
    "fluctara_wasm.d.ts",
    "fluctara_wasm_bg.wasm.d.ts",
)
WORKLET_ARTEFACTS = (WORKLET_WASM_BINARY,)
ARTEFACTS = MAIN_ARTEFACTS + WORKLET_ARTEFACTS
RECIPE = "docs/manual/api/closedloop.md#reproducible-webassembly-build"
_DEPENDENCY_TABLES = ("dependencies", "build-dependencies")
_SKIPPED_DIRS = frozenset({"target", "tests", "benches", "examples", "pkg"})
_WORKSPACE_FILES = ("Cargo.toml", "rust-toolchain.toml", ".cargo/config.toml")


class ProvenanceError(RuntimeError):
    """The repository cannot be described, so no verdict can be given."""


@dataclass(frozen=True)
class Problem:
    """One way the shipped engine no longer matches its record."""

    subject: str
    detail: str

    def render(self) -> str:
        """Render a one-line diagnostic."""

        return f"{self.subject}: {self.detail}"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError as exc:
        raise ProvenanceError(f"missing {path}") from exc


def _path_dependencies(crate_dir: Path, workspace_paths: dict[str, Path]) -> dict[str, Path]:
    """Return the crate's non-dev path dependencies as ``{name: crate directory}``."""

    manifest = _read_toml(crate_dir / "Cargo.toml")
    tables: list[dict[str, Any]] = [manifest.get(name, {}) for name in _DEPENDENCY_TABLES]
    for target in manifest.get("target", {}).values():
        tables.extend(target.get(name, {}) for name in _DEPENDENCY_TABLES)
    found: dict[str, Path] = {}
    for table in tables:
        for name, spec in table.items():
            if not isinstance(spec, dict):
                continue
            package = str(spec.get("package", name))
            if "path" in spec:
                found[package] = (crate_dir / str(spec["path"])).resolve()
            elif spec.get("workspace") is True and package in workspace_paths:
                found[package] = workspace_paths[package]
    return found


def wasm_input_crates(rust_root: Path) -> dict[str, Path]:
    """Return every crate the WebAssembly engine compiles, keyed by package name.

    Optional dependencies are followed whether or not a feature enables them, so the
    set can be larger than what one build compiles; that only asks for a rebuild more
    often, never less.

    Parameters
    ----------
    rust_root
        The Cargo workspace root (``fluctara-rs``).

    Returns
    -------
    dict[str, Path]
        ``fluctara-wasm`` and the transitive closure of its non-dev path dependencies.

    Raises
    ------
    ProvenanceError
        If a manifest on the dependency path is missing.
    """

    root = rust_root.resolve()
    workspace = _read_toml(root / "Cargo.toml").get("workspace", {})
    workspace_paths = {
        name: (root / str(spec["path"])).resolve()
        for name, spec in workspace.get("dependencies", {}).items()
        if isinstance(spec, dict) and "path" in spec
    }
    pending = [(crate, root / "crates" / crate) for crate in WASM_CRATES]
    seen: dict[str, Path] = {}
    while pending:
        name, crate_dir = pending.pop()
        if name in seen:
            continue
        seen[name] = crate_dir
        pending.extend(_path_dependencies(crate_dir, workspace_paths).items())
    return dict(sorted(seen.items()))


def locked_dependencies(rust_root: Path) -> list[str]:
    """Return the ``Cargo.lock`` entries reachable from ``fluctara-wasm``.

    Only the locked packages the engine can depend on enter the fingerprint, so a
    version bump elsewhere in the workspace does not ask for a rebuild. ``Cargo.lock``
    does not separate dev-dependencies, so their entries are included as well.

    Parameters
    ----------
    rust_root
        The Cargo workspace root (``fluctara-rs``).

    Returns
    -------
    list[str]
        Sorted ``"name version source checksum"`` lines.

    Raises
    ------
    ProvenanceError
        If ``Cargo.lock`` is missing or names a dependency it does not lock.
    """

    packages = _read_toml(rust_root / "Cargo.lock").get("package", [])
    by_name: dict[str, list[dict[str, Any]]] = {}
    for package in packages:
        by_name.setdefault(str(package["name"]), []).append(package)

    def resolve(reference: str) -> dict[str, Any]:
        name, _, rest = reference.partition(" ")
        candidates = by_name.get(name, [])
        version = rest.split(" ", 1)[0] if rest else None
        matches = [c for c in candidates if version is None or c.get("version") == version]
        if len(matches) != 1:
            raise ProvenanceError(f"Cargo.lock cannot resolve dependency {reference!r}")
        return matches[0]

    pending = [resolve(crate) for crate in WASM_CRATES]
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    while pending:
        package = pending.pop()
        key = (str(package["name"]), str(package.get("version", "")))
        if key in seen:
            continue
        seen[key] = package
        pending.extend(resolve(str(dep)) for dep in package.get("dependencies", []))
    return sorted(
        f"{p['name']} {p.get('version', '')} {p.get('source', 'path')} {p.get('checksum', '-')}"
        for p in seen.values()
    )


def _crate_files(crate_dir: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(crate_dir.rglob("*")):
        relative = path.relative_to(crate_dir)
        if not path.is_file() or relative.parts[0] in _SKIPPED_DIRS:
            continue
        if any(part.startswith(".") for part in relative.parts):
            continue
        files.append(path)
    return files


def input_fingerprint(repo: Path) -> tuple[list[str], str]:
    """Fingerprint every Rust input of the WebAssembly engine.

    Parameters
    ----------
    repo
        The FLUCTARA repository root.

    Returns
    -------
    tuple[list[str], str]
        The input crate names and the SHA-256 over each input file's relative path and
        content digest, in path order, followed by the locked dependency lines of
        :func:`locked_dependencies`. Tests, benches, examples, build output and dot files
        are not inputs of the library build and are left out.
    """

    rust_root = (repo / RUST_ROOT).resolve()
    crates = wasm_input_crates(rust_root)
    files = [rust_root / name for name in _WORKSPACE_FILES if (rust_root / name).is_file()]
    for crate_dir in crates.values():
        files.extend(_crate_files(crate_dir))
    digest = hashlib.sha256()
    for path in sorted(set(files)):
        digest.update(path.relative_to(rust_root).as_posix().encode())
        digest.update(b"\0")
        digest.update(_sha256(path).encode())
        digest.update(b"\n")
    for line in locked_dependencies(rust_root):
        digest.update(b"Cargo.lock\0")
        digest.update(line.encode())
        digest.update(b"\n")
    return list(crates), digest.hexdigest()


def artefact_digests(
    directory: Path, names: tuple[str, ...] = ARTEFACTS
) -> dict[str, dict[str, int | str]]:
    """Return ``{artefact: {"sha256", "bytes"}}`` for the named artefacts.

    Raises
    ------
    ProvenanceError
        If an artefact is missing from ``directory``.
    """

    digests: dict[str, dict[str, int | str]] = {}
    for name in names:
        path = directory / name
        if not path.is_file():
            raise ProvenanceError(f"missing artefact {path}")
        digests[name] = {"sha256": _sha256(path), "bytes": path.stat().st_size}
    return digests


def build_manifest(repo: Path, rustc: str, wasm_pack: str) -> dict[str, Any]:
    """Describe the shipped artefacts, their inputs and the toolchain that built them."""

    crates, fingerprint = input_fingerprint(repo)
    return {
        "schema": SCHEMA,
        "recipe": RECIPE,
        "toolchain": {"rustc": rustc, "wasm_pack": wasm_pack},
        "inputs": {"crates": crates, "sha256": fingerprint},
        "artefacts": artefact_digests(repo / STATIC_DIR),
    }


def _is_artefact_record(value: object) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("sha256"), str)
        and isinstance(value.get("bytes"), int)
    )


def load_manifest(path: Path) -> dict[str, Any]:
    """Read a provenance manifest and confirm its schema and shape.

    A manifest that leaves anything out is refused rather than read as "nothing to
    compare": every artefact in :data:`ARTEFACTS` must have a ``sha256``/``bytes``
    record, ``inputs`` must name its crates and fingerprint, and ``toolchain`` must name
    ``rustc`` and ``wasm_pack``.

    Raises
    ------
    ProvenanceError
        If the manifest is missing, is not JSON, names another schema, or is incomplete.
    """

    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ProvenanceError(f"missing {path}") from exc
    except json.JSONDecodeError as exc:
        raise ProvenanceError(f"{path} is not JSON: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ProvenanceError(f"{path} does not declare schema {SCHEMA}")
    artefacts = manifest.get("artefacts")
    missing = [
        name
        for name in ARTEFACTS
        if not isinstance(artefacts, dict) or not _is_artefact_record(artefacts.get(name))
    ]
    if missing:
        raise ProvenanceError(f"{path} has no complete record for {', '.join(missing)}")
    inputs = manifest.get("inputs")
    if (
        not isinstance(inputs, dict)
        or not isinstance(inputs.get("crates"), list)
        or not isinstance(inputs.get("sha256"), str)
    ):
        raise ProvenanceError(f"{path} does not record its inputs (crates and sha256)")
    toolchain = manifest.get("toolchain")
    if not isinstance(toolchain, dict) or not all(
        isinstance(toolchain.get(key), str) for key in ("rustc", "wasm_pack")
    ):
        raise ProvenanceError(f"{path} does not record its toolchain (rustc and wasm_pack)")
    return manifest


def check(repo: Path, app: Path | None = None) -> list[Problem]:
    """Compare the shipped engine, its inputs and the app copy with the record.

    Parameters
    ----------
    repo
        The FLUCTARA repository root.
    app
        The fluctara-app repository root, to compare its copy and its manifest too.

    Returns
    -------
    list[Problem]
        Every mismatch found; empty when the shipped engine matches its record.
    """

    manifest = load_manifest(repo / STATIC_DIR / MANIFEST_NAME)
    problems: list[Problem] = []
    crates, fingerprint = input_fingerprint(repo)
    recorded_inputs = manifest["inputs"]
    if recorded_inputs["crates"] != crates:
        problems.append(
            Problem("inputs", f"crates are now {crates}, record has {recorded_inputs['crates']}")
        )
    if recorded_inputs["sha256"] != fingerprint:
        problems.append(
            Problem(
                "inputs",
                "Rust sources compiled into the engine changed since it was built; rebuild it "
                f"({RECIPE}) and run `tools/wasm_provenance.py record`",
            )
        )
    shipped = artefact_digests(repo / STATIC_DIR)
    for name in ARTEFACTS:
        recorded = manifest["artefacts"][name]
        if shipped[name] != recorded:
            problems.append(Problem(name, f"shipped {shipped[name]} != recorded {recorded}"))
    worklet_bytes = int(shipped[WORKLET_WASM_BINARY]["bytes"])
    if worklet_bytes > WORKLET_WASM_MAX_BYTES:
        problems.append(
            Problem(
                WORKLET_WASM_BINARY,
                f"worklet binary {worklet_bytes} B exceeds {WORKLET_WASM_MAX_BYTES}-byte budget",
            )
        )
    if app is not None:
        for artefact_name, app_rel in APP_BINARIES:
            binary_sha = manifest["artefacts"][artefact_name]["sha256"]
            app_path = app / app_rel
            app_sha = _sha256(app_path) if app_path.is_file() else "missing"
            if app_sha != binary_sha:
                problems.append(
                    Problem(str(app_rel), f"app copy {app_sha} != shipped {binary_sha}")
                )
        app_manifest = load_manifest(app / APP_MANIFEST)
        if app_manifest != manifest:
            problems.append(
                Problem(str(APP_MANIFEST), "app manifest differs from the backend record")
            )
    return problems


def rebuild(repo: Path, rustc: str, workdir: Path) -> dict[str, dict[str, int | str]]:
    """Build the engine with the documented recipe in a fresh target directory.

    The repository is copied first so the build cannot touch the working tree, and a
    new ``CARGO_TARGET_DIR`` is used so no earlier build can be reused.

    Parameters
    ----------
    repo
        The FLUCTARA repository root.
    rustc
        The rustup toolchain to build with, as recorded in the manifest.
    workdir
        An empty directory for the copy, the target directory and the package output.

    Returns
    -------
    dict[str, dict[str, int | str]]
        The digests of the four artefacts the build produced.

    Raises
    ------
    ProvenanceError
        If ``wasm-pack`` is not on ``PATH`` or the build fails.
    """

    wasm_pack = shutil.which("wasm-pack")
    if wasm_pack is None:
        raise ProvenanceError("wasm-pack is not on PATH")
    source = workdir / "source"
    shutil.copytree(
        repo / RUST_ROOT, source, ignore=shutil.ignore_patterns("target", "pkg", ".git")
    )
    env = dict(
        os.environ,
        RUSTUP_TOOLCHAIN=rustc,
        CARGO_TARGET_DIR=str(workdir / "target"),
        CARGO_PROFILE_RELEASE_OPT_LEVEL="z",
        CARGO_PROFILE_RELEASE_PANIC="abort",
    )
    sysroot = subprocess.run(
        ["rustc", "--print", "sysroot"], env=env, check=True, capture_output=True, text=True
    ).stdout.strip()
    version = subprocess.run(
        ["rustc", "-vV"], env=env, check=True, capture_output=True, text=True
    ).stdout
    commit = next(
        (
            line.split(":", 1)[1].strip()
            for line in version.splitlines()
            if line.startswith("commit-hash:")
        ),
        "unknown",
    )
    registry = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo")) / "registry" / "src"
    # The AudioWorklet instantiates its engine without imports. With reference types the
    # generated module asks JavaScript to set up a table first.
    env["RUSTFLAGS"] = (
        "-Ctarget-feature=-reference-types "
        f"--remap-path-prefix={sysroot}/lib/rustlib/src/rust=/rustc/{commit} "
        f"--remap-path-prefix={registry}=/cargo/registry/src"
    )
    digests: dict[str, dict[str, int | str]] = {}
    for crate, names, out_name in (
        (WASM_CRATE, MAIN_ARTEFACTS, "pkg-main"),
        (WORKLET_WASM_CRATE, WORKLET_ARTEFACTS, "pkg-worklet"),
    ):
        out_dir = workdir / out_name
        result = subprocess.run(
            [
                wasm_pack,
                "build",
                f"crates/{crate}",
                "--target",
                "web",
                "--release",
                "--out-dir",
                str(out_dir),
            ],
            cwd=source,
            env=env,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise ProvenanceError(
                f"wasm-pack failed ({result.returncode}): {result.stderr[-2000:]}"
            )
        digests.update(artefact_digests(out_dir, names))
    return digests


def record(repo: Path, rustc: str, wasm_pack: str, app: Path | None = None) -> dict[str, Any]:
    """Write the manifest for the shipped artefacts, and the app's copy when given."""

    manifest = build_manifest(repo, rustc, wasm_pack)
    text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (repo / STATIC_DIR / MANIFEST_NAME).write_text(text, encoding="utf-8")
    if app is not None:
        (app / APP_MANIFEST).write_text(text, encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    """Run ``check``, ``rebuild`` or ``record`` from the command line."""

    parser = argparse.ArgumentParser(
        description="Keep the shipped WebAssembly engine tied to the Rust sources it compiles."
    )
    parser.add_argument("command", choices=("check", "rebuild", "record"))
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--app", type=Path, default=None)
    parser.add_argument("--rustc", default=None, help="toolchain for record (default: recorded)")
    parser.add_argument("--wasm-pack", dest="wasm_pack", default=None)
    parser.add_argument(
        "--workdir",
        type=Path,
        default=None,
        help="parent for rebuild's temporary copy and target (default: TMPDIR)",
    )
    args = parser.parse_args(argv)
    repo: Path = args.repo
    try:
        if args.command == "record":
            if not args.rustc or not args.wasm_pack:
                parser.error("record needs --rustc and --wasm-pack")
            manifest = record(repo, args.rustc, args.wasm_pack, args.app)
            print(f"recorded {manifest['artefacts']['fluctara_wasm_bg.wasm']['sha256']}")
            return 0
        if args.command == "check":
            problems = check(repo, args.app)
            for problem in problems:
                print(problem.render(), file=sys.stderr)
            print("wasm provenance: " + ("FAIL" if problems else "PASS"))
            return 1 if problems else 0
        manifest = load_manifest(repo / STATIC_DIR / MANIFEST_NAME)
        rustc = args.rustc or manifest["toolchain"]["rustc"]
        with tempfile.TemporaryDirectory(prefix="wasm-provenance-", dir=args.workdir) as work:
            built = rebuild(repo, rustc, Path(work))
        mismatched = [name for name in ARTEFACTS if built[name] != manifest["artefacts"][name]]
        for name in ARTEFACTS:
            recorded_sha = manifest["artefacts"][name]["sha256"]
            print(f"{name}: built {built[name]['sha256']} recorded {recorded_sha}")
        print("wasm rebuild: " + ("FAIL" if mismatched else "PASS"))
        return 1 if mismatched else 0
    except ProvenanceError as exc:
        print(f"wasm provenance: ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
