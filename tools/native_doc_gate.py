# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Diff-aware Python and Rust native-documentation gate
"""Require native docs on newly added or materially changed public signatures."""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_RUST_PUBLIC = re.compile(
    r"^\s*pub\s+(?!\()(?:(?:async|unsafe)\s+)?"
    r"(?:fn|struct|enum|trait|type|const|static|mod)\s+([A-Za-z_][A-Za-z0-9_]*)"
)


@dataclass(frozen=True)
class Finding:
    """One public declaration whose native documentation is absent."""

    path: str
    line: int
    symbol: str
    language: str

    def render(self) -> str:
        """Render a compiler-style diagnostic."""

        return f"{self.path}:{self.line}: undocumented {self.language} public API `{self.symbol}`"


def _signature_lines(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> range:
    start = min((decorator.lineno for decorator in node.decorator_list), default=node.lineno)
    first_body = node.body[0].lineno if node.body else node.end_lineno or node.lineno
    return range(start, max(node.lineno, first_body - 1) + 1)


def python_findings(source: str, changed: set[int], path: str = "fixture.py") -> list[Finding]:
    """Find changed public Python signatures without native docstrings."""

    tree = ast.parse(source, filename=path)
    findings: list[Finding] = []

    def inspect(nodes: list[ast.stmt], public_parent: bool = True) -> None:
        for node in nodes:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            public = public_parent and not node.name.startswith("_")
            if (
                public
                and changed.intersection(_signature_lines(node))
                and not ast.get_docstring(node)
            ):
                findings.append(Finding(path, node.lineno, node.name, "Python"))
            if isinstance(node, ast.ClassDef) and public:
                inspect(node.body, public_parent=True)

    inspect(tree.body)
    return findings


def _rust_has_docs(lines: list[str], declaration_index: int) -> bool:
    index = declaration_index - 1
    saw_docs = False
    while index >= 0:
        stripped = lines[index].strip()
        if stripped.startswith("///") or stripped.startswith("#[doc"):
            saw_docs = True
        elif stripped == "" or stripped.startswith("#["):
            pass
        else:
            break
        index -= 1
    return saw_docs


def rust_findings(source: str, changed: set[int], path: str = "fixture.rs") -> list[Finding]:
    """Find changed public Rust signatures without native doc comments."""

    lines = source.splitlines()
    findings: list[Finding] = []
    for index, line in enumerate(lines):
        match = _RUST_PUBLIC.match(line)
        if match is None:
            continue
        end = index
        while end + 1 < len(lines) and "{" not in lines[end] and ";" not in lines[end]:
            end += 1
        signature = set(range(index + 1, end + 2))
        if changed.intersection(signature) and not _rust_has_docs(lines, index):
            findings.append(Finding(path, index + 1, match.group(1), "Rust"))
    return findings


def _git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        check=check,
        capture_output=True,
        text=True,
    )
    return result.stdout


def _resolve_base(root: Path, requested: str | None) -> str:
    candidate = requested or "HEAD^"
    if candidate and set(candidate) == {"0"}:
        candidate = "HEAD^"
    valid = (
        subprocess.run(
            ["git", "cat-file", "-e", f"{candidate}^{{commit}}"],
            cwd=root,
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )
    if not valid:
        raise SystemExit(f"native-doc gate cannot resolve base commit: {candidate}")
    return candidate


def changed_lines(root: Path, base: str) -> dict[str, set[int]]:
    """Return added-line numbers by changed Python or Rust source path."""

    diff = _git(
        root,
        "diff",
        "--no-ext-diff",
        "--unified=0",
        base,
        "--",
        "src/fluctara",
        "fluctara-rs/crates",
    )
    result: dict[str, set[int]] = {}
    current: str | None = None
    new_line = 0
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
            result.setdefault(current, set())
            continue
        hunk = _HUNK.match(line)
        if hunk is not None:
            new_line = int(hunk.group(1))
            continue
        if current is None or line.startswith("---"):
            continue
        if line.startswith("+"):
            result[current].add(new_line)
            new_line += 1
        elif not line.startswith("-"):
            new_line += 1
    return {path: lines for path, lines in result.items() if lines}


def run_self_test() -> None:
    """Prove both language checkers reject a deliberately broken fixture."""

    bad_python = "def exposed(value: int) -> int:\n    return value\n"
    good_python = (
        'def exposed(value: int) -> int:\n    """Return the supplied value."""\n    return value\n'
    )
    bad_rust = "pub fn exposed(value: i32) -> i32 { value }\n"
    good_rust = "/// Return the supplied value.\npub fn exposed(value: i32) -> i32 { value }\n"
    if len(python_findings(bad_python, {1})) != 1:
        raise AssertionError("broken Python fixture was not rejected")
    if python_findings(good_python, {1}):
        raise AssertionError("documented Python fixture was rejected")
    if len(rust_findings(bad_rust, {1})) != 1:
        raise AssertionError("broken Rust fixture was not rejected")
    if rust_findings(good_rust, {2}):
        raise AssertionError("documented Rust fixture was rejected")


def main() -> int:
    """Run negative controls and check the selected Git delta."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Git base commit; defaults to HEAD^")
    parser.add_argument("--self-test", action="store_true", help="run only negative controls")
    args = parser.parse_args()
    run_self_test()
    print("native-doc negative controls: PASS (Python, Rust)")
    if args.self_test:
        return 0

    root = Path(__file__).resolve().parents[1]
    base = _resolve_base(root, args.base)
    findings: list[Finding] = []
    checked = 0
    for relative, changed in changed_lines(root, base).items():
        path = root / relative
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        if relative.endswith(".py"):
            current = python_findings(source, changed, relative)
        elif relative.endswith(".rs"):
            current = rust_findings(source, changed, relative)
        else:
            continue
        checked += 1
        findings.extend(current)
    if findings:
        for finding in findings:
            print(finding.render())
        print(f"native-doc gate: FAIL ({len(findings)} undocumented public APIs)")
        return 1
    print(f"native-doc gate: PASS ({checked} changed source files checked against {base})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
