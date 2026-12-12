# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Calibration of the preflight and CI command parity audit
"""Break each parity rule on small inputs and require the audit to name it."""

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
from tools import audit_ci_command_parity as parity
from tools import preflight

SCHEMA = "fluctara.ci-command-parity.v1"


def _inventory(**overrides: Any) -> dict[str, Any]:
    """Return an empty valid inventory with ``overrides`` applied."""
    inventory: dict[str, Any] = {
        "schema": SCHEMA,
        "ci_only": {},
        "local_only": {},
        "local_variants": {},
    }
    inventory.update(overrides)
    return inventory


def test_the_repository_passes_and_reports(capsys: pytest.CaptureFixture[str]) -> None:
    """The committed preflight, workflows and inventory agree."""
    assert parity.main([]) == 0
    assert "CI command parity passed" in capsys.readouterr().out


def test_a_failing_audit_prints_each_violation_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A broken inventory makes the command fail with the violation printed."""
    broken = tmp_path / "ci_command_parity.json"
    broken.write_text(json.dumps(_inventory(schema="fluctara.ci-command-parity.v0")))
    monkeypatch.setattr(parity, "INVENTORY", broken)
    assert parity.main(None) == 1
    assert capsys.readouterr().out == "CI command inventory schema is unsupported\n"


@pytest.mark.parametrize(
    ("words", "directory", "expected"),
    [
        (["python", "-m", "ruff", "check", "src/"], None, "ruff check src/"),
        (["/usr/bin/python3.12", "-m", "pytest", "tests/"], ".", "pytest tests/"),
        ([".venv/bin/python", "tools/x.py"], None, "python tools/x.py"),
        (
            ["bash", "tools/build_versioned_manual.sh", "--verify"],
            None,
            "bash tools/build_versioned_manual.sh --verify",
        ),
        (["build/docs-tools/vale", "docs/manual"], None, "vale docs/manual"),
        (["python", "-m", "json.tool", "a.json"], None, "python -m json.tool a.json"),
        (["python", "-m"], None, "python -m"),
        (
            ["env", "RUSTDOCFLAGS=-D warnings", "cargo", "doc"],
            "fluctara-rs",
            "fluctara-rs: cargo doc",
        ),
        (["COVERAGE_FILE=x", "pytest", "-q"], None, "pytest -q"),
        (
            ["$RUNNER_TEMP/actionlint-bin/actionlint", "-shellcheck="],
            None,
            "actionlint -shellcheck=",
        ),
        (
            ["$RUNNER_TEMP/gitleaks-bin/gitleaks", "git", "--redact", "."],
            None,
            "gitleaks git --redact .",
        ),
        (["echo", "ready"], None, None),
        (["A=1", "B=2"], None, None),
    ],
)
def test_normalise_reads_one_command(
    words: list[str], directory: str | None, expected: str | None
) -> None:
    """Interpreter paths, console modules, assignments and directories normalise one way."""
    assert parity.normalise(words, directory) == expected


def test_ci_commands_reads_steps_directories_heredocs_and_operators(tmp_path: Path) -> None:
    """Every gate command of every step is found once, with where it runs."""
    workflow = tmp_path / "ci-demo.yml"
    workflow.write_text(
        """
name: demo
on: {workflow_call: {}}
defaults:
  run:
    working-directory: fluctara-rs
jobs:
  rust:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - run: cargo fmt --all -- --check
      - run: cargo test --all
        working-directory: .
  python:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: .
    steps:
      - run: |
          pip install --require-hashes -r requirements.txt
          python -m json.tool schema.json >/dev/null
          python tools/a.py \\
            --flag value && ruff check src/ ; echo done | tee out.txt
          python - <<'PY'
          import sys
          print("pytest never runs from here")
          PY
          COVERAGE_PROCESS_CONFIG="$(python - <<'PY'
          print("inline")
          PY
          )"
          # a comment line
          mypy --strict src/ # trailing comment
          ( bandit -r src )
  empty:
    runs-on: ubuntu-latest
  reusable:
    uses: ./.github/workflows/other.yml
""",
        encoding="utf-8",
    )
    lonely = tmp_path / "ci-lonely.yml"
    lonely.write_text("name: lonely\non: {workflow_call: {}}\n", encoding="utf-8")
    plain = tmp_path / "ci-plain.yml"
    plain.write_text(
        "name: plain\non: {workflow_call: {}}\ndefaults: []\njobs:\n  j:\n"
        "    defaults: {run: []}\n    steps:\n      - run: reuse lint\n",
        encoding="utf-8",
    )
    found = parity.ci_commands([workflow, lonely, plain])
    assert found == {
        "fluctara-rs: cargo fmt --all -- --check": {"ci-demo.yml#rust"},
        "cargo test --all": {"ci-demo.yml#rust"},
        "pip install --require-hashes -r requirements.txt": {"ci-demo.yml#python"},
        "python -m json.tool schema.json": {"ci-demo.yml#python"},
        "python tools/a.py --flag value": {"ci-demo.yml#python"},
        "ruff check src/": {"ci-demo.yml#python"},
        "python -": {"ci-demo.yml#python"},
        "mypy --strict src/": {"ci-demo.yml#python"},
        "bandit -r src": {"ci-demo.yml#python"},
        "reuse lint": {"ci-plain.yml#j"},
    }


def test_a_working_directory_that_is_not_text_is_ignored(tmp_path: Path) -> None:
    """A malformed default directory does not invent a location."""
    workflow = tmp_path / "ci-odd.yml"
    workflow.write_text(
        "name: odd\non: {workflow_call: {}}\njobs:\n  j:\n"
        "    defaults: {run: {working-directory: 3}}\n    steps:\n      - run: reuse lint\n",
        encoding="utf-8",
    )
    assert parity.ci_commands([workflow]) == {"reuse lint": {"ci-odd.yml#j"}}


def test_preflight_commands_normalise_the_declared_gates() -> None:
    """Gates read with the preflight interpreter; a non-gate argv keeps its words."""
    root = Path("/repo")
    gates = [
        ("ruff", ["/venv/bin/python", "-m", "ruff", "check", "src/"], root),
        ("fmt", ["cargo", "fmt"], root / "fluctara-rs"),
        ("odd", ["true", "--flag"], root),
    ]
    assert parity.preflight_commands(gates, "/venv/bin/python", root) == {
        "ruff check src/": "ruff",
        "fluctara-rs: cargo fmt": "fmt",
        "true --flag": "odd",
    }


def test_matching_sets_pass_with_setup_variants_and_records() -> None:
    """Setup is not a gate; variants, CI-only and local-only records carry their sides."""
    ci = {
        "ruff check src/": {"a#j"},
        "pip install -r r.txt": {"a#j"},
        "fluctara-rs: maturin build --release": {"a#j"},
        "pytest tests/ --basetemp=/mnt/x": {"a#j"},
        "cargo audit": {"a#j"},
    }
    local = {"ruff check src/": "ruff", "pytest tests/ -x": "pytest", "pre-commit run": "hooks"}
    inventory = _inventory(
        ci_only={"cargo audit": "Needs network."},
        local_only={"pre-commit run": "Runs local hooks."},
        local_variants={
            "pytest tests/ -x": {"ci": "pytest tests/ --basetemp=/mnt/x", "reason": "Custody."}
        },
    )
    assert parity.audit(inventory, ci, local) == []


def test_each_rule_names_its_violation() -> None:
    """Missing reasons, one-sided commands, stale and contradictory records all fail."""
    ci = {"ruff check src/": {"a#j"}, "mypy src/": {"a#j", "b#k"}, "both": {"a#j"}}
    local = {"ruff check src/": "ruff", "bandit -r src": "bandit", "both": "both", "dup": "dup"}
    inventory = _inventory(
        ci_only={"gone": "Retired.", "both": " ", "blank-reason": 3},
        local_only={"absent": "x", "ruff check src/": "Recorded by mistake."},
        local_variants={
            "dup": {"ci": "nowhere", "reason": ""},
            "missing": {"ci": "mypy src/", "reason": "x"},
        },
    )
    assert parity.audit(inventory, ci, local) == [
        "CI-only command 'blank-reason' has no reason",
        "CI-only command 'both' has no reason",
        "local variant 'dup' has no reason",
        "local variant 'dup' names a CI command no step runs",
        "local variant 'missing' is not a preflight gate",
        "preflight gate 'bandit' runs 'bandit -r src', which no CI step runs",
        "CI runs 'mypy src/' (a#j, b#k), which preflight does not run; add it to "
        "tools/preflight.py or record why it is CI-only",
        "CI-only command 'blank-reason' is not run by any CI step",
        "CI-only command 'both' is also a preflight gate",
        "CI-only command 'gone' is not run by any CI step",
        "local-only gate 'absent' is not a preflight gate",
        "local-only gate 'ruff check src/' also runs in CI",
    ]


def test_an_unsupported_schema_stops_the_audit() -> None:
    """Nothing is compared against an inventory of another schema."""
    assert parity.audit({"schema": "other"}, {}, {}) == [
        "CI command inventory schema is unsupported"
    ]


def test_preflight_runs_the_gates_ci_runs_that_a_checkout_can_run() -> None:
    """The gates the audit found missing are preflight gates, under CI's exact command."""
    names = {name for name, _, _ in preflight.STATIC_GATES} | {
        name for name, _, _ in preflight.RUST_GATES
    }
    for name in (
        "CI command parity",
        "CI environment contract",
        "environment alignment",
        "mypy (git hooks)",
        "REUSE compliance",
        "documentation ceilings",
        "native docs self-test",
        "product manual",
        "Sphinx reference",
        "public site",
        "cargo doc",
        "cargo doctest",
    ):
        assert name in names, name
    assert "pre-commit" not in names


def test_the_script_entry_runs_the_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run as a file, as CI and preflight run it, the audit exits with its verdict."""
    script = Path(__file__).resolve().parents[2] / "tools" / "audit_ci_command_parity.py"
    monkeypatch.setattr(sys, "argv", [str(script)])
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(script), run_name="__main__")
    assert result.value.code == 0
