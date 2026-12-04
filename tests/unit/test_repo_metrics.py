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
from typing import TYPE_CHECKING, Any

import pytest

# The maintenance tools live at the repository root, outside the installed
# ``fluctara`` package; ``[tool.pytest.ini_options] pythonpath`` makes it importable.
from tools import repo_metrics

_REPO_ROOT = Path(__file__).resolve().parents[2]

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass
class _FakeRoute:
    path: str
    methods: set[str] | None = None


@dataclass
class _FakeRouter:
    routes: Sequence[Any]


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
    (synthetic_repo / "fluctara-rs" / "crates" / "core" / "benches").mkdir()
    assert repo_metrics.count_rust_crates(synthetic_repo) == 2
    assert repo_metrics.count_rust_benched_crates(synthetic_repo) == 1
    assert repo_metrics.count_rust_modules(synthetic_repo) == 2
    assert repo_metrics.count_rust_tests(synthetic_repo) == 3


def test_rust_counters_ignore_cargo_build_output(synthetic_repo: Path) -> None:
    """Files a build writes under ``target/`` change none of the Rust figures."""
    out = synthetic_repo / "fluctara-rs" / "target" / "debug" / "build" / "core-1" / "out"
    out.mkdir(parents=True)
    (out / "generated.rs").write_text("#[test]\nfn generated() {}\n", encoding="utf-8")
    package = synthetic_repo / "fluctara-rs" / "target" / "package" / "core-0.1.0"
    package.mkdir(parents=True)
    (package / "Cargo.toml").write_text("[package]\nname = 'core'\n", encoding="utf-8")
    (package / "benches").mkdir()

    assert repo_metrics.count_rust_crates(synthetic_repo) == 2
    assert repo_metrics.count_rust_benched_crates(synthetic_repo) == 0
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
    registry: tuple[Sequence[Any], Sequence[Any]] = (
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
    assert metrics.ws_routers >= 14
    assert metrics.rest_operations >= 1900
    assert metrics.ws_endpoints >= 24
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


def _stub_metrics(python_tests: int = 5, rust_tests: int = 2) -> repo_metrics.RepoMetrics:
    return repo_metrics.RepoMetrics(
        rust_crates=17,
        rust_modules=1,
        rust_tests=rust_tests,
        python_modules=1234,
        python_packages=1,
        python_test_files=1,
        python_tests=python_tests,
        rest_routers=1,
        ws_routers=1,
        rest_operations=1,
        ws_endpoints=1,
        sphinx_pages=1,
        persistent_stores=1,
        db_models=1,
    )


def _write_pyproject(root: Path, version: str = "1.2.3", floor: float = 97.5) -> None:
    (root / "pyproject.toml").write_text(
        f'[project]\nversion = "{version}"\n\n[tool.coverage.report]\nfail_under = {floor}\n',
        encoding="utf-8",
    )


def test_count_python_tests_by_layer(synthetic_repo: Path) -> None:
    """A layer counts only its own directory; support modules count where they live."""
    unit = synthetic_repo / "tests" / "unit"
    e2e = synthetic_repo / "tests" / "e2e"
    unit.mkdir()
    e2e.mkdir()
    (unit / "test_u.py").write_text("def test_a():\n    pass\ndef test_b():\n    pass\n")
    (e2e / "support.py").write_text("def test_served():\n    pass\n")

    assert repo_metrics.count_python_tests(synthetic_repo, "unit") == 2
    assert repo_metrics.count_python_tests(synthetic_repo, "e2e") == 1
    assert repo_metrics.count_python_tests(synthetic_repo, "integration") == 0
    assert repo_metrics.count_python_tests(synthetic_repo) == 6


def test_documented_values_formats_counts_layers_version_and_floor(synthetic_repo: Path) -> None:
    """Every marker value renders as the document must show it."""
    _write_pyproject(synthetic_repo)
    (synthetic_repo / "tests" / "unit").mkdir()
    (synthetic_repo / "tests" / "unit" / "test_u.py").write_text("def test_a():\n    pass\n")

    values = repo_metrics.documented_values(_stub_metrics(), synthetic_repo, devices=(30, 4))

    assert values["python_modules"] == "1,200+"
    assert values["total_tests"] == "7"
    assert values["python_tests_unit"] == "1"
    assert values["python_tests_integration"] == "0"
    assert values["python_tests_e2e"] == "0"
    assert values["python_tests_other"] == "4"
    assert values["version"] == "1.2.3"
    assert values["coverage_floor"] == "97.50 %"
    assert values["device_types"] == "30"
    assert values["device_adapters_unqualified"] == "4"
    assert values["rust_benched_crates"] == "0"
    assert values["rust_unbenched_crates"] == "17"


def test_documented_values_loads_the_device_catalogue_when_omitted(
    synthetic_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without injected device counts the catalogue is read."""
    _write_pyproject(synthetic_repo)
    monkeypatch.setattr(repo_metrics, "load_device_counts", lambda _root=synthetic_repo: (7, 2))

    values = repo_metrics.documented_values(_stub_metrics(), synthetic_repo)

    assert (values["device_types"], values["device_adapters_unqualified"]) == ("7", "2")


def test_count_pyo3_exports_counts_registrations_not_declarations(tmp_path: Path) -> None:
    """A declared but unregistered #[pyfunction] is not importable, so it does not count."""
    bindings = tmp_path / "fluctara-rs" / "crates" / "fluctara-python" / "src" / "bindings"
    bindings.mkdir(parents=True)
    (bindings / "audio.rs").write_text(
        "#[pyfunction]\nfn exported() {}\n#[pyfunction]\nfn forgotten() {}\n"
        "#[pyclass]\nstruct Engine;\n"
        "pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {\n"
        "    m.add_class::<Engine>()?;\n"
        "    m.add_function(wrap_pyfunction!(exported, m)?)?;\n"
        "    Ok(())\n}\n",
        encoding="utf-8",
    )
    (bindings.parent / "lib.rs").write_text("m.add_class::<Other>()?;\n", encoding="utf-8")

    assert repo_metrics.count_pyo3_exports(tmp_path) == (2, 1)


def test_documented_values_include_pyo3_registrations(synthetic_repo: Path) -> None:
    """The PyO3 counts are measured from the module source of the repository given."""
    _write_pyproject(synthetic_repo)
    src = synthetic_repo / "fluctara-rs" / "crates" / "fluctara-python" / "src"
    src.mkdir(parents=True)
    (src / "lib.rs").write_text("m.add_class::<A>()?; wrap_pyfunction!(f, m)?;\n", encoding="utf-8")

    values = repo_metrics.documented_values(_stub_metrics(), synthetic_repo, devices=(1, 0))

    assert (values["pyo3_classes"], values["pyo3_functions"]) == ("1", "1")


def test_load_device_counts_reads_the_live_catalogue() -> None:
    """The catalogue count and the unqualified adapters match the catalogue itself."""
    from fluctara.devices.catalog import DEVICE_CATALOG

    types, adapters = repo_metrics.load_device_counts()

    assert types == len(DEVICE_CATALOG)
    assert adapters == sum(
        1
        for info in DEVICE_CATALOG.values()
        if info.integration.value == "adapter_implemented_unqualified"
    )
    assert 0 < adapters < types


@pytest.mark.parametrize(
    ("count", "stated"),
    [
        (0, "0"),
        (17, "17"),
        (99, "99"),
        (100, "100+"),
        (177, "170+"),
        (795, "790+"),
        (1073, "1,000+"),
        (7694, "7,600+"),
        (14226, "14,000+"),
        (15021, "15,000+"),
    ],
)
def test_at_least_states_small_counts_exactly_and_large_ones_as_lower_bounds(
    count: int, stated: str
) -> None:
    """Below 100 exact; above, two significant digits rounded down with a plus."""
    assert repo_metrics.at_least(count) == stated


def test_render_document_sets_markers_and_the_version_badge() -> None:
    """Marked values and the version badge take the measured text; prose stays."""
    text = (
        "![v](https://img.shields.io/badge/version-0.1.0-blue) "
        "<!-- metric:rust_crates -->16<!-- /metric --> crates, "
        "<!-- metric:python_tests_e2e -->151<!-- /metric --> e2e"
    )
    rendered = repo_metrics.render_document(
        text, {"rust_crates": "17", "python_tests_e2e": "177", "version": "0.2.0"}
    )
    assert rendered == (
        "![v](https://img.shields.io/badge/version-0.2.0-blue) "
        "<!-- metric:rust_crates -->17<!-- /metric --> crates, "
        "<!-- metric:python_tests_e2e -->177<!-- /metric --> e2e"
    )


def test_render_document_refuses_an_unknown_marker() -> None:
    """A marker naming nothing measured cannot keep a hand-typed figure."""
    with pytest.raises(ValueError, match="unknown metric marker: invented"):
        repo_metrics.render_document("<!-- metric:invented -->9<!-- /metric -->", {"version": "1"})


def test_stale_figures_names_each_difference() -> None:
    """Each stale marker and a stale version badge are reported; current ones are not."""
    text = (
        "img.shields.io/badge/version-0.1.0-blue <!-- metric:rust_crates -->16<!-- /metric --> "
        "<!-- metric:ws_routers -->15<!-- /metric -->"
    )
    assert repo_metrics.stale_figures(
        text, {"rust_crates": "17", "ws_routers": "15", "version": "0.2.0"}
    ) == [
        "rust_crates: documents '16', measured '17'",
        "version badge: documents '0.1.0', measured '0.2.0'",
    ]


def test_bind_documents_reports_then_rewrites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check mode leaves the file; write mode fixes it; a second check is clean."""
    monkeypatch.setattr(repo_metrics, "DOCUMENTS", ("doc.md",))
    document = tmp_path / "doc.md"
    original = "We ship <!-- metric:rust_crates -->16<!-- /metric --> crates.\n"
    document.write_text(original, encoding="utf-8")
    values = {"rust_crates": "17", "version": "0.2.0"}

    assert repo_metrics.bind_documents(tmp_path, values, write=False) == [
        "doc.md: rust_crates: documents '16', measured '17'"
    ]
    assert document.read_text(encoding="utf-8") == original
    assert len(repo_metrics.bind_documents(tmp_path, values, write=True)) == 1
    assert "-->17<!--" in document.read_text(encoding="utf-8")
    assert repo_metrics.bind_documents(tmp_path, values, write=False) == []


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("No figures here.\n", "carries no metric marker"),
        (
            "<!-- metric:rust_crates -->17<!-- /metric --> and "
            "<!-- metric:Bad-Name -->3<!-- /metric -->",
            "carries a malformed metric marker",
        ),
    ],
)
def test_bind_documents_refuses_documents_that_bind_nothing_or_hide_a_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str, message: str
) -> None:
    """A document without markers, or with one the pattern cannot read, is refused."""
    monkeypatch.setattr(repo_metrics, "DOCUMENTS", ("doc.md",))
    (tmp_path / "doc.md").write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        repo_metrics.bind_documents(tmp_path, {"rust_crates": "17", "version": "1"}, write=False)


def test_main_check_and_write_modes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--check fails on a stale figure, --write fixes it, and --check then passes."""
    monkeypatch.setattr(repo_metrics, "DOCUMENTS", ("doc.md",))
    monkeypatch.setattr(repo_metrics, "_REPO_ROOT", tmp_path)
    monkeypatch.setattr(repo_metrics, "collect", lambda: _stub_metrics())
    monkeypatch.setattr(
        repo_metrics, "documented_values", lambda _metrics: {"rust_crates": "17", "version": "1"}
    )
    (tmp_path / "doc.md").write_text("<!-- metric:rust_crates -->16<!-- /metric -->\n")

    assert repo_metrics.main(["--check"]) == 1
    assert "doc.md: rust_crates: documents '16', measured '17'" in capsys.readouterr().out
    assert repo_metrics.main(["--write"]) == 0
    assert "rewrote 1 stale figure(s)" in capsys.readouterr().out
    assert repo_metrics.main(["--check"]) == 0


def test_repository_documents_match_the_measurement() -> None:
    """The bound README and architecture pages state the counts the tree has now.

    This is the gate: a change that adds tests, routers, modules or devices, or moves
    the coverage floor or version, fails here until `python tools/repo_metrics.py
    --write` refreshes the documents.
    """
    values = repo_metrics.documented_values(repo_metrics.collect())
    stale = repo_metrics.bind_documents(_REPO_ROOT, values, write=False)
    assert stale == [], "run `python tools/repo_metrics.py --write`: " + "; ".join(stale)


def test_rst_render_stale_and_bind_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Docutils substitutions in ``.rst`` documents report, rewrite, and pass cleanly."""
    monkeypatch.setattr(repo_metrics, "DOCUMENTS", ("doc.rst",))
    doc = tmp_path / "doc.rst"
    original = (
        "We ship |metric:rust_crates| crates (v\\ |metric:version|).\n\n"
        ".. |metric:rust_crates| replace:: 16\n"
        ".. |metric:version| replace:: 0.3.0\n"
    )
    doc.write_text(original, encoding="utf-8")
    values = {"rust_crates": "20", "version": "0.3.0"}

    assert repo_metrics.stale_figures(original, values, rst=True) == [
        "rust_crates: documents '16', measured '20'"
    ]
    assert repo_metrics.bind_documents(tmp_path, values, write=False) == [
        "doc.rst: rust_crates: documents '16', measured '20'"
    ]
    assert doc.read_text(encoding="utf-8") == original
    assert len(repo_metrics.bind_documents(tmp_path, values, write=True)) == 1
    assert ".. |metric:rust_crates| replace:: 20" in doc.read_text(encoding="utf-8")
    assert repo_metrics.bind_documents(tmp_path, values, write=False) == []
    assert repo_metrics.bind_documents(tmp_path, values, write=True) == []


def test_rst_render_refuses_unknown_marker() -> None:
    """An ``.rst`` substitution naming an unknown metric cannot keep a hand-typed figure."""
    with pytest.raises(ValueError, match="unknown metric marker: invented"):
        repo_metrics.render_document(
            ".. |metric:invented| replace:: 9\n", {"version": "1"}, rst=True
        )


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("No figures here.\n", "carries no metric marker"),
        (
            "Bad |metric:Bad-Name| and |metric:rust_crates|.\n"
            ".. |metric:rust_crates| replace:: 20\n",
            "carries a malformed metric marker",
        ),
        (
            "Count |metric:rust_crates|.\n"
            ".. |metric:rust_crates| replace:: 20\n"
            ".. |metric:version| replace: 0.3.0\n",
            "carries a malformed metric marker",
        ),
        (
            "Count |metric:rust_crates|.\n"
            ".. |metric:rust_crates| replace:: 20\n"
            ".. |metric:rust_crates| replace:: 20\n",
            "defines duplicate metric substitution",
        ),
        (
            "Count |metric:rust_crates| and |metric:version|.\n"
            ".. |metric:rust_crates| replace:: 20\n",
            "references undefined metric substitution: version",
        ),
        (
            "Count |metric:rust_crates|.\n"
            ".. |metric:rust_crates| replace:: 20\n"
            ".. |metric:version| replace:: 0.3.0\n",
            "defines unused metric substitution: version",
        ),
    ],
)
def test_bind_documents_refuses_invalid_rst_substitutions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str, message: str
) -> None:
    """Every malformed, duplicate, undefined, or orphan ``.rst`` substitution is refused."""
    monkeypatch.setattr(repo_metrics, "DOCUMENTS", ("doc.rst",))
    (tmp_path / "doc.rst").write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        repo_metrics.bind_documents(
            tmp_path, {"rust_crates": "20", "version": "0.3.0"}, write=False
        )


def test_ensure_local_fluctara_preempts_or_refuses_decoy_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A foreign or decoy ``fluctara`` package is preempted on ``sys.path`` or refused."""
    import os
    import subprocess
    from types import ModuleType

    decoy_root = tmp_path / "decoy"
    decoy_pkg = decoy_root / "fluctara"
    decoy_pkg.mkdir(parents=True)
    (decoy_pkg / "__init__.py").write_text('"""decoy"""\n', encoding="utf-8")

    # 1. Fresh subprocess with decoy earlier on PYTHONPATH: _REPO_ROOT/src preempts it.
    env = {**os.environ, "PYTHONPATH": str(decoy_root)}
    tool_path = str(_REPO_ROOT / "tools" / "repo_metrics.py")
    probe = (
        "import importlib.util, pathlib, sys; "
        f"spec = importlib.util.spec_from_file_location('rm', {tool_path!r}); "
        "mod = importlib.util.module_from_spec(spec); sys.modules['rm'] = mod; "
        "spec.loader.exec_module(mod); mod._ensure_local_fluctara(); "
        "import fluctara; print(pathlib.Path(fluctara.__file__).resolve())"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe], env=env, check=True, capture_output=True, text=True
    )
    assert Path(proc.stdout.strip()).is_relative_to((_REPO_ROOT / "src").resolve())

    # 2. Prepending _REPO_ROOT/src succeeds and is idempotent on repeat calls.
    monkeypatch.setattr(sys, "path", [str(decoy_root), *sys.path])
    repo_metrics._ensure_local_fluctara(_REPO_ROOT)
    assert sys.path[0] == str((_REPO_ROOT / "src").resolve())
    repo_metrics._ensure_local_fluctara(_REPO_ROOT)
    assert sys.path[0] == str((_REPO_ROOT / "src").resolve())

    # 3. Foreign fluctara loaded in sys.modules fails closed for both loaders.
    decoy_mod = ModuleType("fluctara")
    decoy_mod.__file__ = str(decoy_pkg / "__init__.py")
    monkeypatch.setitem(sys.modules, "fluctara", decoy_mod)
    with pytest.raises(RuntimeError, match="expected inside"):
        repo_metrics.load_registry(_REPO_ROOT)
    with pytest.raises(RuntimeError, match="expected inside"):
        repo_metrics.load_device_counts(_REPO_ROOT)


def test_write_mode_refuses_dirty_git_working_tree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--write`` refuses a dirty Git checkout and succeeds once the tree is clean."""
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "config", "user.email", "test@example.invalid"], check=True
    )
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Test"], check=True)
    doc = tmp_path / "doc.md"
    doc.write_text("<!-- metric:rust_crates -->16<!-- /metric -->\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "doc.md"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "-m", "init"], check=True)

    monkeypatch.setattr(repo_metrics, "DOCUMENTS", ("doc.md",))
    monkeypatch.setattr(repo_metrics, "_REPO_ROOT", tmp_path)
    monkeypatch.setattr(repo_metrics, "collect", lambda: _stub_metrics())
    monkeypatch.setattr(
        repo_metrics, "documented_values", lambda _metrics: {"rust_crates": "17", "version": "1"}
    )

    untracked = tmp_path / "scratch.py"
    untracked.write_text("x = 1\n", encoding="utf-8")
    assert repo_metrics.main(["--write"]) == 1
    assert "refusing --write on a dirty working tree" in capsys.readouterr().err
    assert "-->16<!--" in doc.read_text(encoding="utf-8")

    untracked.unlink()
    assert repo_metrics.main(["--write"]) == 0
    assert "rewrote 1 stale figure(s)" in capsys.readouterr().out
    assert "-->17<!--" in doc.read_text(encoding="utf-8")
