# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ecosystem inventory
"""Keep the structural inventory in ``ECOSYSTEM.md`` equal to the code.

``ECOSYSTEM.md`` describes the whole system in prose and diagrams. Its tables of
backend domains and packages, Rust crates, WebSocket routers and CI workflows are
generated here from the tree itself: package and module docstrings, each crate's
``Cargo.toml``, the router registry and the workflow files. Counts come from
``tools/repo_metrics.py`` through its own markers.

Every backend package or top-level module must belong to exactly one domain in
:data:`DOMAINS`. A new package that nobody placed, or a placed package that no
longer exists, fails the check, so the document's map changes with the code.

Generated tables sit between invisible markers,
``<!-- ecosystem:begin NAME -->`` and ``<!-- ecosystem:end NAME -->``.
``--write`` rewrites them and ``--check`` exits non-zero naming each difference;
a unit test runs the same check.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = "ECOSYSTEM.md"

#: Backend domains in document order, each with the top-level packages and modules
#: under ``src/fluctara`` that belong to it.
DOMAINS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Service core and API surface",
        (
            "api",
            "ws",
            "server.py",
            "cli",
            "config.py",
            "logging.py",
            "middleware",
            "contracts",
            "canonical.py",
            "constants.py",
            "utc_instants.py",
            "session_time.py",
            "size_limits.py",
            "first_use.py",
            "refusals.py",
            "i18n",
            "webhooks",
        ),
    ),
    (
        "Accounts, commerce and platform",
        (
            "platform",
            "multitenant",
            "enterprise",
            "billing",
            "commerce",
            "licensing",
            "marketplace",
            "sdk",
            "embed",
            "mail",
            "notifications",
            "workspaces",
            "catalogue",
            "hub",
        ),
    ),
    (
        "Audio, studio and sensory output",
        (
            "audio",
            "audiovisual",
            "generation",
            "studio",
            "cymatics",
            "visualization",
            "immersive",
            "webxr",
            "voice",
            "voiceai",
            "sacredgeometry",
        ),
    ),
    (
        "Sessions, protocols and personalisation",
        (
            "sessions",
            "protocols",
            "protocol_compiler",
            "protocolgen",
            "programmes",
            "entrainment",
            "evs",
            "closedloop",
            "safety",
            "personalization",
            "scheduling",
            "sleep",
            "therapy",
            "wellness",
            "wellnessai",
            "coherencehealing",
            "timing",
            "temporal",
            "normalisation",
            "advancedai",
        ),
    ),
    (
        "Devices, biosignals and personal data",
        (
            "devices",
            "sensory_atlas.py",
            "biometrics",
            "fnirs",
            "hardwarev2",
            "mobile",
            "replay",
            "qualification",
            "active_sensing",
            "edge_runtime",
            "context",
            "health_data",
            "profiles",
            "datacollection",
        ),
    ),
    (
        "Science, evidence and research",
        (
            "scpn",
            "cosmic",
            "spaceweather",
            "lif.py",
            "lif_store.py",
            "causal",
            "experiments",
            "evidence",
            "evidence_findings",
            "claims",
            "clinical",
            "clinicalcert",
            "clinicalvalidation",
            "research",
            "researchcollab",
            "outcomes",
            "parity",
            "stats.py",
            "_scipy_stats.py",
            "dp.py",
            "federated",
            "predictive",
            "intelligence",
            "analytics",
            "reporting",
        ),
    ),
    (
        "Learning, history and community",
        (
            "learn",
            "content",
            "atlas",
            "history",
            "inspection",
            "community",
            "collab",
            "collaboration",
            "rewards",
            "globalexp",
            "expansion",
        ),
    ),
    (
        "Privacy, persistence and operations",
        (
            "privacy",
            "db",
            "ops",
            "telemetry",
        ),
    ),
)

_BEGIN = "<!-- ecosystem:begin {name} -->"
_END = "<!-- ecosystem:end {name} -->"
_NO_SUMMARY = "—"


@dataclass(frozen=True)
class BackendUnit:
    """One top-level backend package or module under ``src/fluctara``."""

    name: str
    summary: str


def _tracked_files(root: Path, prefix: str) -> list[str]:
    """Return repository-relative paths under ``prefix``, tracked files only in a Git tree.

    Outside a Git checkout (a test fixture tree, an unpacked archive) every file
    on disk counts.
    """
    try:
        listed = subprocess.run(
            ["git", "ls-files", "--", prefix],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    except OSError, subprocess.CalledProcessError:
        listed = []
    if listed:
        return sorted(listed)
    base = root / prefix
    return sorted(
        path.relative_to(root).as_posix()
        for path in base.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )


def _first_docstring_line(path: Path) -> str:
    """Return the first line of a module docstring, or a dash when there is none."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except OSError, SyntaxError, UnicodeDecodeError:
        return _NO_SUMMARY
    doc = ast.get_docstring(tree)
    if not doc or not doc.strip():
        return _NO_SUMMARY
    return doc.strip().splitlines()[0].strip()


def backend_units(root: Path) -> dict[str, BackendUnit]:
    """Collect every top-level package and module of the ``fluctara`` package."""
    package_root = "src/fluctara"
    names: set[str] = set()
    for rel in _tracked_files(root, package_root):
        if not rel.endswith(".py"):
            continue
        parts = rel[len(package_root) + 1 :].split("/")
        if parts != ["__init__.py"]:
            names.add(parts[0])
    collected: dict[str, BackendUnit] = {}
    for name in sorted(names):
        if name.endswith(".py"):
            summary_source = root / package_root / name
        else:
            summary_source = root / package_root / name / "__init__.py"
        collected[name] = BackendUnit(name=name, summary=_first_docstring_line(summary_source))
    return collected


def domain_problems(units: dict[str, BackendUnit]) -> list[str]:
    """Name every package placed in no domain, in two domains, or missing from the tree."""
    problems: list[str] = []
    placed: dict[str, str] = {}
    for domain, names in DOMAINS:
        for name in names:
            if name in placed:
                problems.append(f"{name} is placed in both {placed[name]!r} and {domain!r}")
            placed[name] = domain
            if name not in units:
                problems.append(f"{name} is placed in {domain!r} but no longer exists")
    for name in sorted(set(units) - set(placed)):
        problems.append(
            f"{name} belongs to no domain: add it to DOMAINS in tools/ecosystem_inventory.py "
            "and describe it in ECOSYSTEM.md"
        )
    return problems


def _cell(text: str) -> str:
    """Escape a value for one Markdown table cell."""
    return text.replace("|", "\\|")


def render_domains(units: dict[str, BackendUnit]) -> str:
    """Render one table per domain: each package or module with its docstring summary.

    Sizes are deliberately absent: they change with almost every unit of work and
    are cited through ``tools/repo_metrics.py`` instead.
    """
    lines: list[str] = []
    for domain, names in DOMAINS:
        lines.extend(["", f"#### {domain}", "", "| Package | Summary |", "| --- | --- |"])
        for name in names:
            unit = units.get(name)
            if unit is None:
                continue
            label = f"`{name}`" if name.endswith(".py") else f"`{name}/`"
            lines.append(f"| {label} | {_cell(unit.summary)} |")
    return "\n".join(lines).rstrip("\n")


def render_crates(root: Path) -> str:
    """Render the Rust workspace members with their declared descriptions."""
    workspace = tomllib.loads((root / "fluctara-rs" / "Cargo.toml").read_text(encoding="utf-8"))
    members: list[str] = workspace["workspace"]["members"]
    lines = ["| Crate | Description |", "| --- | --- |"]
    for member in members:
        manifest = tomllib.loads(
            (root / "fluctara-rs" / member / "Cargo.toml").read_text(encoding="utf-8")
        )
        package = manifest["package"]
        description = str(package.get("description", _NO_SUMMARY))
        lines.append(f"| `{package['name']}` | {_cell(description)} |")
    return "\n".join(lines)


def render_websockets(root: Path) -> str:
    """Render the WebSocket router modules registered by the API registry."""
    source = (root / "src" / "fluctara" / "api" / "v1" / "registry.py").read_text(encoding="utf-8")
    match = re.search(r"^WS_ROUTERS\b[^=]*=\s*\[(.*?)^\]", source, flags=re.MULTILINE | re.DOTALL)
    modules = re.findall(r'LazyRouter\("([^"]+)"', match.group(1)) if match else []
    lines = ["| Router module | Summary |", "| --- | --- |"]
    for module in modules:
        path = root / "src" / Path(*module.split("."))
        file = path.with_suffix(".py") if path.with_suffix(".py").exists() else path / "__init__.py"
        lines.append(f"| `{module}` | {_cell(_first_docstring_line(file))} |")
    return "\n".join(lines)


def render_workflows(root: Path) -> str:
    """Render the CI workflow files with their names and whether the CI coordinator calls them."""
    workflow_dir = root / ".github" / "workflows"
    coordinator = (workflow_dir / "ci.yml").read_text(encoding="utf-8")
    lines = ["| Workflow file | Name | Run by |", "| --- | --- | --- |"]
    for path in sorted(workflow_dir.glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        match = re.search(r"^name:\s*(.+)$", text, flags=re.MULTILINE)
        name = match.group(1).strip().strip("\"'") if match else path.stem
        if path.name == "ci.yml":
            runner = "push and pull request (coordinator)"
        elif f"./.github/workflows/{path.name}" in coordinator:
            runner = "`ci.yml`"
        else:
            runner = "its own triggers"
        lines.append(f"| `{path.name}` | {_cell(name)} | {runner} |")
    return "\n".join(lines)


def render_sections(root: Path) -> dict[str, str]:
    """Return every generated section's Markdown keyed by its marker name."""
    units = backend_units(root)
    return {
        "domains": render_domains(units),
        "crates": render_crates(root),
        "websockets": render_websockets(root),
        "workflows": render_workflows(root),
    }


def apply_sections(text: str, sections: dict[str, str]) -> tuple[str, list[str]]:
    """Replace each marked block with its generated body; report missing markers."""
    problems: list[str] = []
    for name, body in sections.items():
        begin = _BEGIN.format(name=name)
        end = _END.format(name=name)
        pattern = re.compile(re.escape(begin) + r"\n(?:.*?\n)?" + re.escape(end), flags=re.DOTALL)
        found = pattern.search(text)
        if found is None:
            problems.append(f"{DOCUMENT} lacks the {begin} … {end} block")
            continue
        text = f"{text[: found.start()]}{begin}\n{body}\n{end}{text[found.end() :]}"
    return text, problems


def check(root: Path) -> list[str]:
    """Return every reason the document differs from the code (empty when current)."""
    units = backend_units(root)
    problems = domain_problems(units)
    document = root / DOCUMENT
    current = document.read_text(encoding="utf-8")
    updated, marker_problems = apply_sections(current, render_sections(root))
    problems.extend(marker_problems)
    if updated != current:
        problems.append(
            f"{DOCUMENT} inventory is stale: run python tools/ecosystem_inventory.py --write"
        )
    return problems


def write(root: Path) -> list[str]:
    """Rewrite the generated blocks in place and return the problems that remain."""
    units = backend_units(root)
    problems = domain_problems(units)
    document = root / DOCUMENT
    updated, marker_problems = apply_sections(
        document.read_text(encoding="utf-8"), render_sections(root)
    )
    document.write_text(updated, encoding="utf-8")
    return problems + marker_problems


def main(argv: list[str] | None = None) -> int:
    """Run ``--check`` (the default) or ``--write`` against the repository."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="rewrite the generated blocks")
    mode.add_argument(
        "--check", action="store_true", help="report differences without writing (default)"
    )
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repository root")
    args = parser.parse_args(argv)
    problems = write(args.root) if args.write else check(args.root)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
