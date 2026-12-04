# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Repository Metrics
"""Single source of truth for the codebase counts the documentation cites.

The README, ``ARCHITECTURE.md``, ``ECOSYSTEM.md``, ``PIPELINE.md`` and
``CHANGELOG.md`` quote crate, module, endpoint and test totals. Hand-maintained,
those numbers drift out of date the moment code changes and contradict one
another across files. This module
derives every figure directly from the working tree and the live FastAPI router
registry, so the documentation can be regenerated and verified rather than
guessed.

Run ``python tools/repo_metrics.py`` for a Markdown table or
``python tools/repo_metrics.py --json`` for machine-readable output.

The documents in ``DOCUMENTS`` carry their figures between invisible markers —
``<!-- metric:NAME -->value<!-- /metric -->`` in Markdown and Docutils
substitutions ``.. |metric:NAME| replace:: value`` in reStructuredText — and the
README version badge carries the ``pyproject.toml`` version. ``--write`` rewrites
every marked value from the measurement and ``--check`` exits non-zero naming each
stale one; a unit test runs the same check, so a documented count cannot drift
silently. Counts below 100 are stated exactly; larger ones as a lower bound at two
significant digits ("14,000+"), which stays true as the code grows and changes
only when a boundary is crossed.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[1]

# HTTP methods FastAPI registers automatically for every route; they are not part
# of the authored API surface and would double-count each documented operation.
_IGNORED_METHODS = frozenset({"HEAD", "OPTIONS"})

_TEST_DEF = re.compile(r"^\s*(?:async\s+)?def\s+test_")
_RUST_TEST = re.compile(r"#\[(?:tokio::)?test\]")
_CARGO_PACKAGE = re.compile(r"^[ \t]*\[package\]", re.MULTILINE)
_PERSISTENT_STORE = re.compile(r"^\s*class\s+\w+\([^)]*\bPersistentEngineMixin\b")
_MARKER = re.compile(r"<!-- metric:(?P<name>[a-z0-9_]+) -->(?P<value>.*?)<!-- /metric -->")
_MARKER_OPENING = re.compile(r"<!-- metric:")
_RST_SUB_DEF = re.compile(
    r"^\.\. \|metric:(?P<name>[a-z0-9_]+)\| replace:: (?P<value>.*)$",
    re.MULTILINE,
)
_RST_SUB_REF = re.compile(r"\|metric:(?P<name>[a-z0-9_]+)\|")
_RST_METRIC_TOKEN = re.compile(r"\|metric:")
_RST_DEF_LINE = re.compile(r"^\.\.\s+.*\|metric:", re.MULTILINE)
_VERSION_BADGE = re.compile(
    r"(?P<prefix>img\.shields\.io/badge/version-)(?P<value>[^-/)]+)(?P<suffix>-)"
)

#: Test layers under ``tests`` counted on their own; the rest is reported as "other".
TEST_LAYERS: tuple[str, ...] = ("unit", "integration", "e2e")

#: Documents whose figures are bound to the measurement through metric markers.
DOCUMENTS: tuple[str, ...] = (
    "README.md",
    "ARCHITECTURE.md",
    "ECOSYSTEM.md",
    "PIPELINE.md",
    "VALIDATION.md",
    "docs/manual/index.md",
    "docs/manual/architecture/overview.md",
    "docs/manual/architecture/rust-crates.md",
    "docs/manual/getting-started/overview.md",
    "docs/sphinx/index.rst",
    "docs/sphinx/getting-started/overview.rst",
    "docs/sphinx/architecture/rust-crates.rst",
    "docs/sphinx/benchmarks/coverage.rst",
)


class _Route(Protocol):
    """Minimal Starlette/FastAPI route shape used by the surface counters."""

    path: str


class _RouteCarrier(Protocol):
    """Any object exposing a ``routes`` collection (an APIRouter or app)."""

    routes: Sequence[_Route]


@dataclass(frozen=True)
class RepoMetrics:
    """A complete, regenerable snapshot of the documented codebase counts.

    Attributes
    ----------
    rust_crates
        Workspace members under ``fluctara-rs`` declaring a ``[package]`` table.
    rust_modules
        ``.rs`` source files across the Rust workspace.
    rust_tests
        ``#[test]`` and ``#[tokio::test]`` attributes across the Rust workspace.
    python_modules
        ``.py`` files under ``src/fluctara`` (including ``__init__`` files).
    python_packages
        Directories under ``src/fluctara`` that carry an ``__init__.py``.
    python_test_files
        ``test_*.py`` files under ``tests``.
    python_tests
        ``def test_`` / ``async def test_`` definitions under ``tests``.
    rest_routers
        REST ``APIRouter`` entries registered in the lazy router registry.
    ws_routers
        WebSocket ``APIRouter`` entries registered in the lazy router registry.
    rest_operations
        Distinct ``(path, method)`` REST operations, excluding ``HEAD``/``OPTIONS``.
    ws_endpoints
        Distinct WebSocket endpoint paths.
    sphinx_pages
        ``.rst`` source pages under ``docs/sphinx``.
    persistent_stores
        ``PersistentEngineMixin`` subclasses (database-backed domain stores)
        under ``src/fluctara``.
    db_models
        ``__tablename__`` declarations (SQLAlchemy tables) under ``src/fluctara``.
    """

    rust_crates: int
    rust_modules: int
    rust_tests: int
    python_modules: int
    python_packages: int
    python_test_files: int
    python_tests: int
    rest_routers: int
    ws_routers: int
    rest_operations: int
    ws_endpoints: int
    sphinx_pages: int
    persistent_stores: int
    db_models: int

    @property
    def total_tests(self) -> int:
        """Combined Python and Rust test count."""
        return self.python_tests + self.rust_tests


def _rust_workspace_files(root: Path, pattern: str) -> Iterator[Path]:
    """Yield workspace files matching ``pattern``, skipping Cargo's ``target`` output.

    A build writes generated ``.rs`` files (and copies of manifests) under
    ``target/``; counting them would make a figure depend on whether the
    checkout has been built.
    """
    workspace = root / "fluctara-rs"
    for path in workspace.rglob(pattern):
        if "target" not in path.relative_to(workspace).parts:
            yield path


def count_rust_crates(root: Path) -> int:
    """Count Rust workspace members that declare their own ``[package]``."""
    return sum(
        1
        for cargo in _rust_workspace_files(root, "Cargo.toml")
        if _CARGO_PACKAGE.search(cargo.read_text(encoding="utf-8"))
    )


def count_rust_benched_crates(root: Path) -> int:
    """Count Rust workspace package crates that carry a ``benches/`` directory."""
    return sum(
        1
        for cargo in _rust_workspace_files(root, "Cargo.toml")
        if _CARGO_PACKAGE.search(cargo.read_text(encoding="utf-8"))
        and (cargo.parent / "benches").is_dir()
    )


def count_rust_modules(root: Path) -> int:
    """Count ``.rs`` source files across the Rust workspace, build output excluded."""
    return sum(1 for _ in _rust_workspace_files(root, "*.rs"))


def count_rust_tests(root: Path) -> int:
    """Count ``#[test]`` and ``#[tokio::test]`` attributes in the workspace sources."""
    return sum(
        len(_RUST_TEST.findall(source.read_text(encoding="utf-8")))
        for source in _rust_workspace_files(root, "*.rs")
    )


def count_python_modules(root: Path) -> int:
    """Count ``.py`` files under ``src/fluctara`` (``__init__`` files included)."""
    return sum(1 for _ in (root / "src" / "fluctara").rglob("*.py"))


def count_python_packages(root: Path) -> int:
    """Count directories under ``src/fluctara`` that form a package."""
    return sum(1 for _ in (root / "src" / "fluctara").rglob("__init__.py"))


def count_python_test_files(root: Path) -> int:
    """Count ``test_*.py`` files under ``tests``."""
    return sum(1 for _ in (root / "tests").rglob("test_*.py"))


def count_python_tests(root: Path, layer: str | None = None) -> int:
    """Count test-function definitions across the ``tests`` tree, or one layer of it.

    ``layer`` names a directory directly under ``tests`` (``unit``, ``integration``,
    ``e2e``); without it every ``.py`` file under ``tests`` counts.
    """
    total = 0
    base = root / "tests" if layer is None else root / "tests" / layer
    for source in base.rglob("*.py"):
        for line in source.read_text(encoding="utf-8").splitlines():
            if _TEST_DEF.match(line):
                total += 1
    return total


def count_sphinx_pages(root: Path) -> int:
    """Count ``.rst`` documentation pages under ``docs/sphinx``."""
    return sum(1 for _ in (root / "docs" / "sphinx").rglob("*.rst"))


def count_persistent_stores(root: Path) -> int:
    """Count ``PersistentEngineMixin`` subclasses under ``src/fluctara``.

    The mixin's own definition (``class PersistentEngineMixin:``) carries no base
    list and is deliberately not matched — only the domain stores built on it.
    """
    total = 0
    for source in (root / "src" / "fluctara").rglob("*.py"):
        for line in source.read_text(encoding="utf-8").splitlines():
            if _PERSISTENT_STORE.match(line):
                total += 1
    return total


def count_db_models(root: Path) -> int:
    """Count SQLAlchemy ``__tablename__`` declarations under ``src/fluctara``."""
    total = 0
    for source in (root / "src" / "fluctara").rglob("*.py"):
        total += source.read_text(encoding="utf-8").count("__tablename__")
    return total


def _rest_operations(routers: Iterable[_RouteCarrier]) -> int:
    """Count distinct ``(path, method)`` REST operations across the routers."""
    operations: set[tuple[str, str]] = set()
    for router in routers:
        for route in router.routes:
            methods = getattr(route, "methods", None)
            if not methods:
                continue
            for method in methods:
                if method in _IGNORED_METHODS:
                    continue
                operations.add((route.path, method))
    return len(operations)


def _ws_endpoints(routers: Iterable[_RouteCarrier]) -> int:
    """Count distinct WebSocket endpoint paths across the routers."""
    paths: set[str] = set()
    for router in routers:
        for route in router.routes:
            paths.add(route.path)
    return len(paths)


def count_api_surface(
    rest_routers: Sequence[_RouteCarrier],
    ws_routers: Sequence[_RouteCarrier],
) -> tuple[int, int, int, int]:
    """Return ``(rest_routers, ws_routers, rest_operations, ws_endpoints)``."""
    return (
        len(rest_routers),
        len(ws_routers),
        _rest_operations(rest_routers),
        _ws_endpoints(ws_routers),
    )


def _ensure_local_fluctara(root: Path = _REPO_ROOT) -> None:
    """Prepend ``root / 'src'`` to ``sys.path`` and refuse foreign ``fluctara`` imports."""
    expected_src = (root / "src").resolve()
    src_entry = str(expected_src)
    if sys.path[:1] != [src_entry]:
        sys.path.insert(0, src_entry)
    import fluctara

    module_file = getattr(fluctara, "__file__", None)
    if module_file is None or not Path(module_file).resolve().is_relative_to(expected_src):
        raise RuntimeError(
            f"fluctara resolved to {module_file!r}, expected inside {str(expected_src)!r}"
        )


def _working_tree_dirty(root: Path) -> list[str]:
    """Return ``git status --porcelain`` lines when ``root`` is a Git checkout."""
    if not (root / ".git").exists():
        return []
    proc = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.splitlines()


def load_registry(root: Path = _REPO_ROOT) -> tuple[list[_RouteCarrier], list[_RouteCarrier]]:
    """Load every registered REST and WebSocket router from the lazy registry."""
    _ensure_local_fluctara(root)
    from fluctara.api.v1.registry import ROUTERS, WS_ROUTERS

    rest = [lazy.load() for lazy in ROUTERS]
    ws = [lazy.load() for lazy in WS_ROUTERS]
    return rest, ws


def collect(
    root: Path = _REPO_ROOT,
    registry: tuple[Sequence[_RouteCarrier], Sequence[_RouteCarrier]] | None = None,
) -> RepoMetrics:
    """Gather every documented metric from ``root`` and the router registry."""
    if registry is None:
        registry = load_registry(root)
    rest_routers, ws_routers = registry
    rest_count, ws_count, rest_ops, ws_eps = count_api_surface(rest_routers, ws_routers)
    return RepoMetrics(
        rust_crates=count_rust_crates(root),
        rust_modules=count_rust_modules(root),
        rust_tests=count_rust_tests(root),
        python_modules=count_python_modules(root),
        python_packages=count_python_packages(root),
        python_test_files=count_python_test_files(root),
        python_tests=count_python_tests(root),
        rest_routers=rest_count,
        ws_routers=ws_count,
        rest_operations=rest_ops,
        ws_endpoints=ws_eps,
        sphinx_pages=count_sphinx_pages(root),
        persistent_stores=count_persistent_stores(root),
        db_models=count_db_models(root),
    )


_PYO3_CLASS = re.compile(r"\badd_class::<")
_PYO3_FUNCTION = re.compile(r"\bwrap_pyfunction!\(")


def count_pyo3_exports(root: Path) -> tuple[int, int]:
    """Count the classes and functions the PyO3 module registers.

    A ``#[pyclass]`` or ``#[pyfunction]`` that is never registered is not importable
    from ``fluctara_engine``, so registrations (``add_class::<`` and
    ``wrap_pyfunction!(``) are what the module exports.

    Returns
    -------
    tuple[int, int]
        Registered classes and registered functions under
        ``fluctara-rs/crates/fluctara-python/src``.
    """
    classes = functions = 0
    for source in (root / "fluctara-rs" / "crates" / "fluctara-python" / "src").rglob("*.rs"):
        text = source.read_text(encoding="utf-8")
        classes += len(_PYO3_CLASS.findall(text))
        functions += len(_PYO3_FUNCTION.findall(text))
    return classes, functions


def load_device_counts(root: Path = _REPO_ROOT) -> tuple[int, int]:
    """Count catalogued device types and those with an unqualified local adapter.

    Returns
    -------
    tuple[int, int]
        Every entry of ``DEVICE_CATALOG``, and the entries whose integration is
        ``adapter_implemented_unqualified``.
    """
    _ensure_local_fluctara(root)
    from fluctara.devices.catalog import DEVICE_CATALOG

    adapters = sum(
        1
        for info in DEVICE_CATALOG.values()
        if info.integration.value == "adapter_implemented_unqualified"
    )
    return len(DEVICE_CATALOG), adapters


def at_least(count: int) -> str:
    """State ``count`` exactly below 100, otherwise as a two-significant-digit lower bound.

    Examples: ``17`` → ``"17"``, ``177`` → ``"170+"``, ``14226`` → ``"14,000+"``.
    """
    if count < 100:
        return f"{count:,}"
    step = 10 ** (len(str(count)) - 2)
    return f"{count // step * step:,}+"


def documented_values(
    metrics: RepoMetrics,
    root: Path = _REPO_ROOT,
    devices: tuple[int, int] | None = None,
) -> dict[str, str]:
    """Render every value a document marker may cite.

    Parameters
    ----------
    metrics
        The measured counts; each field and ``total_tests`` render through
        ``at_least``, plus ``python_tests_<layer>`` for each of ``TEST_LAYERS`` and
        ``python_tests_other`` for the remainder of ``python_tests``, and
        ``pyo3_classes`` / ``pyo3_functions`` from ``count_pyo3_exports(root)``.
    root
        Repository whose ``tests`` layers are counted and whose ``pyproject.toml``
        supplies ``version`` and the combined ``coverage_floor``
        (``[tool.coverage.report] fail_under``).
    devices
        Catalogued device types and unqualified local adapters; loaded from the
        catalogue when omitted.

    Returns
    -------
    dict[str, str]
        Marker name to the exact text the document must show.
    """
    values = {name: at_least(count) for name, count in asdict(metrics).items()}
    values["total_tests"] = at_least(metrics.total_tests)
    layered = 0
    for layer in TEST_LAYERS:
        count = count_python_tests(root, layer)
        layered += count
        values[f"python_tests_{layer}"] = at_least(count)
    values["python_tests_other"] = at_least(metrics.python_tests - layered)
    pyo3_classes, pyo3_functions = count_pyo3_exports(root)
    values["pyo3_classes"] = at_least(pyo3_classes)
    values["pyo3_functions"] = at_least(pyo3_functions)
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    values["version"] = str(pyproject["project"]["version"])
    floor = float(pyproject["tool"]["coverage"]["report"]["fail_under"])
    values["coverage_floor"] = f"{floor:.2f} %"
    device_types, unqualified_adapters = (
        devices if devices is not None else load_device_counts(root)
    )
    values["device_types"] = at_least(device_types)
    values["device_adapters_unqualified"] = at_least(unqualified_adapters)
    benched_crates = count_rust_benched_crates(root)
    values["rust_benched_crates"] = at_least(benched_crates)
    values["rust_unbenched_crates"] = at_least(max(0, metrics.rust_crates - benched_crates))
    return values


def _validate_rst_markers(relative: str, text: str) -> None:
    """Verify Docutils ``|metric:NAME|`` substitutions are well-formed and matched."""
    defs = list(_RST_SUB_DEF.finditer(text))
    if not defs:
        raise ValueError(f"{relative} carries no metric marker")
    if len(_RST_METRIC_TOKEN.findall(text)) != len(_RST_SUB_REF.findall(text)) or len(
        _RST_DEF_LINE.findall(text)
    ) != len(defs):
        raise ValueError(f"{relative} carries a malformed metric marker")
    def_names = [match["name"] for match in defs]
    defined = set(def_names)
    if len(defined) != len(def_names):
        raise ValueError(f"{relative} defines duplicate metric substitution")
    body = _RST_SUB_DEF.sub("", text)
    referenced = {match["name"] for match in _RST_SUB_REF.finditer(body)}
    missing = sorted(referenced - defined)
    if missing:
        raise ValueError(
            f"{relative} references undefined metric substitution: {', '.join(missing)}"
        )
    orphan = sorted(defined - referenced)
    if orphan:
        raise ValueError(f"{relative} defines unused metric substitution: {', '.join(orphan)}")


def render_document(text: str, values: Mapping[str, str], *, rst: bool = False) -> str:
    """Return ``text`` with every metric marker and the version badge set from ``values``.

    Raises
    ------
    ValueError
        If a marker names a value that is not measured; an unknown name would
        otherwise keep whatever figure was typed by hand.
    """
    if rst:

        def rst_sub(match: re.Match[str]) -> str:
            name = match["name"]
            if name not in values:
                raise ValueError(f"unknown metric marker: {name}")
            return f".. |metric:{name}| replace:: {values[name]}"

        return _RST_SUB_DEF.sub(rst_sub, text)

    def marker(match: re.Match[str]) -> str:
        name = match["name"]
        if name not in values:
            raise ValueError(f"unknown metric marker: {name}")
        return f"<!-- metric:{name} -->{values[name]}<!-- /metric -->"

    def badge(match: re.Match[str]) -> str:
        return f"{match['prefix']}{values['version']}{match['suffix']}"

    return _VERSION_BADGE.sub(badge, _MARKER.sub(marker, text))


def stale_figures(text: str, values: Mapping[str, str], *, rst: bool = False) -> list[str]:
    """Describe each marked figure or version badge in ``text`` that differs from ``values``."""
    pattern = _RST_SUB_DEF if rst else _MARKER
    stale = [
        f"{match['name']}: documents {match['value']!r}, measured {values[match['name']]!r}"
        for match in pattern.finditer(text)
        if values.get(match["name"], match["value"]) != match["value"]
    ]
    if not rst:
        stale.extend(
            f"version badge: documents {match['value']!r}, measured {values['version']!r}"
            for match in _VERSION_BADGE.finditer(text)
            if match["value"] != values["version"]
        )
    return stale


def bind_documents(root: Path, values: Mapping[str, str], *, write: bool) -> list[str]:
    """Check, and with ``write`` rewrite, every document in ``DOCUMENTS``.

    Parameters
    ----------
    root
        Repository root the document paths are relative to.
    values
        Output of ``documented_values``.
    write
        Rewrite stale documents in place instead of only reporting them.

    Returns
    -------
    list[str]
        One ``path: detail`` line per stale figure found before any rewrite.

    Raises
    ------
    ValueError
        If a document carries no marker (it would bind nothing), a marker the pattern
        cannot read (it would be skipped silently) or one naming an unknown value.
    """
    findings: list[str] = []
    for relative in DOCUMENTS:
        path = root / relative
        text = path.read_text(encoding="utf-8")
        is_rst = path.suffix == ".rst"
        if is_rst:
            _validate_rst_markers(relative, text)
        else:
            markers = len(_MARKER.findall(text))
            if markers == 0:
                raise ValueError(f"{relative} carries no metric marker")
            if len(_MARKER_OPENING.findall(text)) != markers:
                raise ValueError(f"{relative} carries a malformed metric marker")
        rendered = render_document(text, values, rst=is_rst)
        findings.extend(
            f"{relative}: {detail}" for detail in stale_figures(text, values, rst=is_rst)
        )
        if write and rendered != text:
            path.write_text(rendered, encoding="utf-8")
    return findings


_ROWS: tuple[tuple[str, str], ...] = (
    ("Rust crates", "rust_crates"),
    ("Rust modules (.rs)", "rust_modules"),
    ("Rust tests", "rust_tests"),
    ("Python modules", "python_modules"),
    ("Python packages", "python_packages"),
    ("Python test files", "python_test_files"),
    ("Python tests", "python_tests"),
    ("REST routers", "rest_routers"),
    ("WebSocket routers", "ws_routers"),
    ("REST operations", "rest_operations"),
    ("WebSocket endpoints", "ws_endpoints"),
    ("Sphinx pages", "sphinx_pages"),
    ("Persistent stores", "persistent_stores"),
    ("Database models", "db_models"),
)


def render_markdown(metrics: RepoMetrics) -> str:
    """Render ``metrics`` as a Markdown table with a combined-test footer."""
    data = asdict(metrics)
    lines = ["| Metric | Count |", "| --- | ---: |"]
    lines.extend(f"| {label} | {data[field]:,} |" for label, field in _ROWS)
    lines.append(f"| **Total tests** | **{metrics.total_tests:,}** |")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: print the metrics as Markdown (default) or JSON, or bind the documents."""
    parser = argparse.ArgumentParser(description="Regenerate Fluctara documentation counts.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON instead of a Markdown table",
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="exit 1 when a documented figure differs from the measurement",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="rewrite every marked figure in the bound documents from the measurement",
    )
    namespace = parser.parse_args(argv)
    if namespace.write:
        dirty = _working_tree_dirty(_REPO_ROOT)
        if dirty:
            print("refusing --write on a dirty working tree:", file=sys.stderr)
            for entry in dirty:
                print(f"  {entry}", file=sys.stderr)
            return 1
    metrics = collect()
    if namespace.check or namespace.write:
        findings = bind_documents(_REPO_ROOT, documented_values(metrics), write=namespace.write)
        for finding in findings:
            print(finding)
        if namespace.write:
            print(f"rewrote {len(findings)} stale figure(s)")
            return 0
        return 1 if findings else 0
    if namespace.json:
        payload = asdict(metrics)
        payload["total_tests"] = metrics.total_tests
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(render_markdown(metrics))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
