# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — TODO lane and execution registry parity checks
"""Cover the parity checker, including the drift that prompted it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tools.check_todo_registry_parity import (
    END_MARKER,
    START_MARKER,
    main,
    parity_violations,
    parse_projection,
    parse_registry,
)


def registry_text(**states: str) -> str:
    """Return a registry document holding the given card states."""
    return json.dumps({"tasks": [{"id": card, "state": state} for card, state in states.items()]})


def todo_text(rows: str, *, markers: bool = True) -> str:
    """Return a TODO lane whose marked table contains the given rows."""
    header = "| Task | Outcome | State | Dependencies | Backlog | Completion |"
    table = f"{header}\n|---|---|---|---|---|---|\n"
    body = f"{START_MARKER}\n{table}{rows}\n{END_MARKER}\n" if markers else f"{table}{rows}\n"
    return f"# Lane\n\nprose mentioning OPS-01 outside the table\n\n{body}\nmore prose\n"


def row(card: str, state: str) -> str:
    """Return one status row in the lane's table format."""
    return f"| {card} | Outcome text | {state} | REL-03 | [Card](card.md#x) | — |"


class TestParseRegistry:
    """The state owner's side of the comparison."""

    def test_reads_every_card_and_its_state(self) -> None:
        assert parse_registry(registry_text(**{"OPS-01": "BLOCKED_DECISION"})) == {
            "OPS-01": "BLOCKED_DECISION"
        }

    @pytest.mark.parametrize(
        "text",
        [
            "[]",
            '{"tasks": {}}',
            '{"tasks": [{"state": "DONE"}]}',
            '{"tasks": [{"id": "OPS-01"}]}',
            '{"tasks": [{"id": "OPS-01", "state": 3}]}',
        ],
    )
    def test_refuses_a_document_it_cannot_trust(self, text: str) -> None:
        with pytest.raises(ValueError):
            parse_registry(text)


class TestParseProjection:
    """The lane's side, read only from inside the markers."""

    def test_reads_rows_between_the_markers(self) -> None:
        text = todo_text("\n".join([row("OPS-01", "READY"), row("AMB-A3", "WAITING")]))
        assert parse_projection(text) == {"OPS-01": "READY", "AMB-A3": "WAITING"}

    def test_ignores_a_card_id_mentioned_in_prose(self) -> None:
        # The lane names cards throughout its narrative; only the table is status.
        assert parse_projection(todo_text(row("AMB-A3", "WAITING"))) == {"AMB-A3": "WAITING"}

    def test_refuses_a_lane_without_ordered_markers(self) -> None:
        with pytest.raises(ValueError):
            parse_projection(todo_text(row("OPS-01", "READY"), markers=False))
        with pytest.raises(ValueError):
            parse_projection(f"{END_MARKER}\n{row('OPS-01', 'READY')}\n{START_MARKER}\n")


class TestParityViolations:
    """What the two documents can disagree about."""

    def test_silent_when_they_agree(self) -> None:
        assert parity_violations({"OPS-01": "DONE"}, {"OPS-01": "DONE"}) == []

    def test_reports_the_drift_that_prompted_this_tool(self) -> None:
        # Exactly the 2026-09-06 state: three cards blocked, the lane showing one
        # of them as READY, which is the row a fresh agent would act on first.
        registry = {
            "OPS-01": "BLOCKED_DECISION",
            "AMB-A3": "BLOCKED_DECISION",
            "GRANT-01": "BLOCKED_DECISION",
        }
        projection = {"OPS-01": "READY", "AMB-A3": "WAITING", "GRANT-01": "WAITING"}
        assert parity_violations(registry, projection) == [
            "AMB-A3: table says WAITING, registry says BLOCKED_DECISION",
            "GRANT-01: table says WAITING, registry says BLOCKED_DECISION",
            "OPS-01: table says READY, registry says BLOCKED_DECISION",
        ]

    def test_reports_a_card_the_table_never_projects(self) -> None:
        assert parity_violations({"PEX-01": "DONE"}, {}) == [
            "PEX-01: registry holds DONE but the table has no row"
        ]

    def test_reports_a_row_for_a_card_that_does_not_exist(self) -> None:
        assert parity_violations({}, {"OLD-99": "DONE"}) == [
            "OLD-99: shown as DONE but the registry has no such card"
        ]


class TestMain:
    """The command, including a checkout that holds neither private document."""

    def test_passes_when_the_two_agree(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        registry = tmp_path / "registry.json"
        todo = tmp_path / "TODO.md"
        registry.write_text(registry_text(**{"OPS-01": "BLOCKED_DECISION"}), encoding="utf-8")
        todo.write_text(todo_text(row("OPS-01", "BLOCKED_DECISION")), encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["check", "--registry", str(registry), "--todo", str(todo)])
        assert main() == 0
        assert "agree" in capsys.readouterr().out

    def test_fails_and_names_each_disagreement(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        registry = tmp_path / "registry.json"
        todo = tmp_path / "TODO.md"
        registry.write_text(registry_text(**{"OPS-01": "BLOCKED_DECISION"}), encoding="utf-8")
        todo.write_text(todo_text(row("OPS-01", "READY")), encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["check", "--registry", str(registry), "--todo", str(todo)])
        assert main() == 1
        assert "table says READY" in capsys.readouterr().err

    def test_says_so_rather_than_passing_quietly_when_absent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Both documents are private and gitignored. A checkout without them is
        # normal, but a check that cannot see its subject must not read as a pass.
        monkeypatch.setattr(
            "sys.argv",
            ["check", "--registry", str(tmp_path / "none.json"), "--todo", str(tmp_path / "no.md")],
        )
        assert main() == 0
        assert "not checked" in capsys.readouterr().out
