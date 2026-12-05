# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The compiled engine's stub declares what the typed wrappers use
"""The engine stub declares every engine member, with no fallback for undeclared names.

The stub ships in the engine wheel and mypy reads it from the binding crate, so the
wrappers in ``src/fluctara`` are typed against it rather than against an untyped module.
CI also runs ``mypy.stubtest`` against the built engine, which checks that the stub
declares every member with its signature; these tests check, without the engine, that
the stub keeps declaring what the wrappers import and offers no catch-all.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STUB = ROOT / "fluctara-rs" / "crates" / "fluctara-python" / "fluctara_engine.pyi"
TYPED_WRAPPERS = (
    "src/fluctara/biometrics/processing.py",
    "src/fluctara/entrainment/runner.py",
    "src/fluctara/intelligence/correlation.py",
)


def _engine_imports(path: Path) -> set[str]:
    """Return every name a module imports from ``fluctara_engine``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "fluctara_engine"
        for alias in node.names
    }


def _stub_declarations() -> dict[str, ast.stmt]:
    """Return the stub's top-level classes and functions by name."""
    tree = ast.parse(STUB.read_text(encoding="utf-8"))
    return {
        node.name: node for node in tree.body if isinstance(node, ast.ClassDef | ast.FunctionDef)
    }


def test_every_engine_name_the_typed_wrappers_import_is_declared() -> None:
    """A wrapper importing an undeclared name would fall back to an untyped value."""
    declared = _stub_declarations()
    for wrapper in TYPED_WRAPPERS:
        imported = _engine_imports(ROOT / wrapper)
        assert imported, f"{wrapper} imports nothing from fluctara_engine"
        missing = sorted(imported - declared.keys())
        assert not missing, f"{wrapper} imports undeclared engine names: {missing}"


def test_every_declared_engine_class_is_final() -> None:
    """PyO3 classes cannot be subclassed, and the stub says so for each one."""
    # The TypedDicts describe the dicts the engine returns; only the PyO3 classes are final.
    classes = [
        node
        for node in _stub_declarations().values()
        if isinstance(node, ast.ClassDef)
        and not any(isinstance(base, ast.Name) and base.id == "TypedDict" for base in node.bases)
    ]
    assert classes
    for node in classes:
        decorators = {d.id for d in node.decorator_list if isinstance(d, ast.Name)}
        assert "final" in decorators, f"{node.name} is not marked @final"


def test_the_stub_has_no_catch_all_for_undeclared_names() -> None:
    """With no module ``__getattr__``, an undeclared name is an error, not ``Any``."""
    tree = ast.parse(STUB.read_text(encoding="utf-8"))
    functions = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    assert "__getattr__" not in functions
