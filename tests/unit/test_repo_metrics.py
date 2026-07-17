# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Repository Metrics
"""The metrics tool is the single source of truth behind the documentation counts.

If its counters drift, the README and architecture docs silently re-stale. These
tests pin the counting logic against synthetic trees (where the expected answer is
known exactly) and assert floor contracts against the real repository so the tool
stays wired to the live router registry without coupling to volatile totals.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

# The maintenance tools live at the repository root, outside the installed
# ``fluctara`` package, so make the repo root importable before importing them.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools import repo_metrics  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass
class _FakeRoute:
    path: str
    methods: set[str] | None = None


@dataclass
class _FakeRouter:
    routes: list[_FakeRoute]


def _make_python_tree(root: Path) -> None:
    """Build a minimal ``src/fluctara`` + ``tests`` + ``docs`` tree."""
    pkg = root / "src" / "fluctara"
    sub = pkg / "audio"
    sub.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "server.py").write_text("x = 1\n", encoding="utf-8")
    (sub / "__init__.py").write_text("", encoding="utf-8")
    # Two stores count; the mixin definition itself (no base list) must not.
    (sub / "store.py").write_text(
        "class AudioStore(PersistentEngineMixin):\n"
        "    __tablename__ = 'a'\n"
        "class WellnessStore(BaseStore, PersistentEngineMixin):\n"
        "    pass\n",
        encoding="utf-8",
    )
    (pkg / "persistent.py").write_text(
        "class PersistentEngineMixin:\n    pass\n__tablename__ = 'b'\n__tablename__ = 'c'\n",
        encoding="utf-8",
    )

    tests = root / "tests"
    tests.mkdir()
    (tests / "test_alpha.py").write_text(
        "def test_one():\n    pass\n\nasync def test_two():\n    pass\n\ndef helper():\n    pass\n",
        encoding="utf-8",
    )
    (tests / "test_beta.py").write_text("def test_three():\n    pass\n", encoding="utf-8")
    (tests / "conftest.py").write_text("# not a test file\n", encoding="utf-8")

    sphinx = root / "docs" / "sphinx" / "api"
    sphinx.mkdir(parents=True)
    (root / "docs" / "sphinx" / "index.rst").write_text("idx\n", encoding="utf-8")
    (sphinx / "audio.rst").write_text("audio\n", encoding="utf-8")


def _make_rust_tree(root: Path) -> None:
    """Build a minimal ``fluctara-rs`` workspace with crates and tests."""
    workspace = root / "fluctara-rs"
    crate_a = workspace / "crates" / "core" / "src"
    crate_b = workspace / "crates" / "audio" / "src"
    crate_a.mkdir(parents=True)
    crate_b.mkdir(parents=True)
    # Workspace root Cargo.toml has no [package] table and must not be counted.
    (workspace / "Cargo.toml").write_text("[workspace]\nmembers = []\n", encoding="utf-8")
    (workspace / "crates" / "core" / "Cargo.toml").write_text(
        "[package]\nname = 'core'\n", encoding="utf-8"
    )
    (workspace / "crates" / "audio" / "Cargo.toml").write_text(
        "[package]\nname = 'audio'\n", encoding="utf-8"
    )
    (crate_a / "lib.rs").write_text(
        "#[test]\nfn a() {}\n#[tokio::test]\nasync fn b() {}\n", encoding="utf-8"
    )
    (crate_b / "lib.rs").write_text("#[test]\nfn c() {}\n", encoding="utf-8")


@pytest.fixture
def synthetic_repo(tmp_path: Path) -> Path:
    _make_python_tree(tmp_path)
    _make_rust_tree(tmp_path)
    return tmp_path


def test_rust_counters(synthetic_repo: Path) -> None:
    assert repo_metrics.count_rust_crates(synthetic_repo) == 2
    assert repo_metrics.count_rust_modules(synthetic_repo) == 2
    assert repo_metrics.count_rust_tests(synthetic_repo) == 3


def test_python_counters(synthetic_repo: Path) -> None:
    # __init__ ×2 + server.py + store.py + persistent.py
    assert repo_metrics.count_python_modules(synthetic_repo) == 5
    assert repo_metrics.count_python_packages(synthetic_repo) == 2
    assert repo_metrics.count_python_test_files(synthetic_repo) == 2
    assert repo_metrics.count_python_tests(synthetic_repo) == 3


def test_doc_and_persistence_counters(synthetic_repo: Path) -> None:
    assert repo_metrics.count_sphinx_pages(synthetic_repo) == 2
    # AudioStore + WellnessStore; the bare mixin definition is excluded.
    assert repo_metrics.count_persistent_stores(synthetic_repo) == 2
    assert repo_metrics.count_db_models(synthetic_repo) == 3


def test_api_surface_counts_unique_operations_ignoring_head_options() -> None:
    rest = [
        _FakeRouter(
            [
                _FakeRoute("/a", {"GET", "HEAD", "OPTIONS"}),
                _FakeRoute("/a", {"POST"}),
                _FakeRoute("/health", None),  # mount with no methods, skipped
            ]
        ),
        _FakeRouter([_FakeRoute("/a", {"GET"})]),  # duplicate of the first GET
    ]
    ws = [_FakeRouter([_FakeRoute("/ws/x"), _FakeRoute("/ws/y")])]

    rest_routers, ws_routers, rest_ops, ws_eps = repo_metrics.count_api_surface(rest, ws)

    assert rest_routers == 2
    assert ws_routers == 1
    # (/a, GET) + (/a, POST) — HEAD/OPTIONS and the duplicate GET collapse.
    assert rest_ops == 2
    assert ws_eps == 2


def test_collect_uses_injected_registry(synthetic_repo: Path) -> None:
    registry: tuple[Sequence[object], Sequence[object]] = (
        [_FakeRouter([_FakeRoute("/a", {"GET"})])],
        [_FakeRouter([_FakeRoute("/ws/x")])],
    )
    metrics = repo_metrics.collect(root=synthetic_repo, registry=registry)

    assert metrics.rust_crates == 2
    assert metrics.python_tests == 3
    assert metrics.rest_routers == 1
    assert metrics.ws_endpoints == 1
    assert metrics.total_tests == metrics.python_tests + metrics.rust_tests == 6


def test_load_registry_returns_live_routers() -> None:
    rest, ws = repo_metrics.load_registry()
    assert rest and ws
    assert all(hasattr(router, "routes") for router in (*rest, *ws))


def test_collect_against_real_repo_meets_floor_contracts() -> None:
    metrics = repo_metrics.collect()
    # Floors, not exact totals: the tool must track growth without breaking on it.
    assert metrics.rust_crates >= 16
    assert metrics.python_modules >= 500
    assert metrics.python_tests >= 4000
    assert metrics.rest_routers >= 170
    assert metrics.ws_routers >= 15
    assert metrics.rest_operations >= 1900
    assert metrics.ws_endpoints >= 25
    assert metrics.sphinx_pages >= 50
    # Guards against naming drift: the old orm_engine.py counter silently hit 0
    # when the modules were renamed, and the docs kept quoting a dead figure.
    assert metrics.persistent_stores >= 50
    assert metrics.db_models >= 20
    assert metrics.total_tests == metrics.python_tests + metrics.rust_tests


def test_render_markdown_contains_every_row() -> None:
    metrics = repo_metrics.RepoMetrics(
        rust_crates=16,
        rust_modules=140,
        rust_tests=545,
        python_modules=548,
        python_packages=75,
        python_test_files=401,
        python_tests=8918,
        rest_routers=175,
        ws_routers=15,
        rest_operations=2075,
        ws_endpoints=25,
        sphinx_pages=55,
        persistent_stores=54,
        db_models=20,
    )
    table = repo_metrics.render_markdown(metrics)

    assert "| Rust crates | 16 |" in table
    assert "| Python tests | 8,918 |" in table  # thousands separator applied
    assert "**Total tests**" in table
    assert "9,463" in table  # 8918 + 545


def test_main_markdown_output(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = repo_metrics.RepoMetrics(
        rust_crates=1,
        rust_modules=1,
        rust_tests=2,
        python_modules=1,
        python_packages=1,
        python_test_files=1,
        python_tests=3,
        rest_routers=1,
        ws_routers=1,
        rest_operations=1,
        ws_endpoints=1,
        sphinx_pages=1,
        persistent_stores=1,
        db_models=1,
    )
    monkeypatch.setattr(repo_metrics, "collect", lambda: stub)

    assert repo_metrics.main([]) == 0
    out = capsys.readouterr().out
    assert "| Metric | Count |" in out
    assert "**Total tests**" in out


def test_main_json_output(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = repo_metrics.RepoMetrics(
        rust_crates=1,
        rust_modules=1,
        rust_tests=2,
        python_modules=1,
        python_packages=1,
        python_test_files=1,
        python_tests=3,
        rest_routers=1,
        ws_routers=1,
        rest_operations=1,
        ws_endpoints=1,
        sphinx_pages=1,
        persistent_stores=1,
        db_models=1,
    )
    monkeypatch.setattr(repo_metrics, "collect", lambda: stub)

    assert repo_metrics.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["rust_crates"] == 1
    assert payload["total_tests"] == 5  # 3 Python + 2 Rust


def test_module_runs_as_script(monkeypatch: pytest.MonkeyPatch) -> None:
    """The ``__main__`` guard executes end-to-end against the real repository."""
    import runpy

    monkeypatch.setattr(sys, "argv", ["repo_metrics.py"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(
            str(_REPO_ROOT / "tools" / "repo_metrics.py"),
            run_name="__main__",
        )
    assert exit_info.value.code == 0
