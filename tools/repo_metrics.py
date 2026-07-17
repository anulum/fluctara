# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Repository Metrics
"""Single source of truth for the codebase counts the documentation cites.

The README, ``ARCHITECTURE.md``, ``PIPELINE.md`` and ``CHANGELOG.md`` quote crate,
module, endpoint and test totals. Hand-maintained, those numbers drift out of
date the moment code changes and contradict one another across files. This module
derives every figure directly from the working tree and the live FastAPI router
registry, so the documentation can be regenerated and verified rather than
guessed.

Run ``python tools/repo_metrics.py`` for a Markdown table or
``python tools/repo_metrics.py --json`` for machine-readable output.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[1]

# HTTP methods FastAPI registers automatically for every route; they are not part
# of the authored API surface and would double-count each documented operation.
_IGNORED_METHODS = frozenset({"HEAD", "OPTIONS"})

_TEST_DEF = re.compile(r"^\s*(?:async\s+)?def\s+test_")
_RUST_TEST = re.compile(r"#\[(?:tokio::)?test\]")
_CARGO_PACKAGE = re.compile(r"^[ \t]*\[package\]", re.MULTILINE)
_PERSISTENT_STORE = re.compile(r"^\s*class\s+\w+\([^)]*\bPersistentEngineMixin\b")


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


def count_rust_crates(root: Path) -> int:
    """Count Rust workspace members that declare their own ``[package]``."""
    return sum(
        1
        for cargo in (root / "fluctara-rs").rglob("Cargo.toml")
        if _CARGO_PACKAGE.search(cargo.read_text(encoding="utf-8"))
    )


def count_rust_modules(root: Path) -> int:
    """Count ``.rs`` source files across the Rust workspace."""
    return sum(1 for _ in (root / "fluctara-rs").rglob("*.rs"))


def count_rust_tests(root: Path) -> int:
    """Count ``#[test]`` and ``#[tokio::test]`` attributes in the workspace."""
    return sum(
        len(_RUST_TEST.findall(source.read_text(encoding="utf-8")))
        for source in (root / "fluctara-rs").rglob("*.rs")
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


def count_python_tests(root: Path) -> int:
    """Count test-function definitions across the ``tests`` tree."""
    total = 0
    for source in (root / "tests").rglob("*.py"):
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


def load_registry() -> tuple[list[_RouteCarrier], list[_RouteCarrier]]:
    """Load every registered REST and WebSocket router from the lazy registry."""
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
        registry = load_registry()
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
    """CLI entry point: print the metrics as Markdown (default) or JSON."""
    parser = argparse.ArgumentParser(description="Regenerate Fluctara documentation counts.")
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON instead of a Markdown table",
    )
    namespace = parser.parse_args(argv)
    metrics = collect()
    if namespace.json:
        payload = asdict(metrics)
        payload["total_tests"] = metrics.total_tests
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(render_markdown(metrics))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
