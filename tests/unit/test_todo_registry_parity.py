# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — TODO lane and execution registry parity checks
"""Exercise the existing parity command with real files and child processes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from tools.check_todo_registry_parity import (
    END_MARKER,
    START_MARKER,
    parse_projection,
    parse_registry,
)

COMMAND = Path(__file__).resolve().parents[2] / "tools/check_todo_registry_parity.py"


def registry_text(**states: str) -> str:
    """Encode the real registry's task-list shape.

    Parameters
    ----------
    states : str
        Exact card IDs supplied as keyword keys, with their stored states.

    Returns
    -------
    str
        UTF-8-compatible JSON containing the task IDs and states.
    """
    return json.dumps({"tasks": [{"id": card, "state": state} for card, state in states.items()]})


def row(card: str, state: str) -> str:
    """Format a task row in the production projection's column order.

    Parameters
    ----------
    card : str
        Exact ID placed in the first column.
    state : str
        State placed in the third column.

    Returns
    -------
    str
        Markdown row with the remaining projection columns.
    """
    return f"| {card} | Outcome text | {state} | REL-03 | [Card](card.md#x) | — |"


def todo_text(rows: str) -> str:
    """Place projection rows between the production markers.

    Parameters
    ----------
    rows : str
        Newline-separated Markdown rows.

    Returns
    -------
    str
        Marked TODO table with narrative text outside the markers.
    """
    return (
        f"# Lane\n\nprose mentioning OPS-01 outside the table\n\n{START_MARKER}\n"
        "| Task | Outcome | State | Dependencies | Backlog | Completion |\n"
        f"|---|---|---|---|---|---|\n{rows}\n{END_MARKER}\nmore prose\n"
    )


def run_checker(
    tmp_path: Path, registry: str | None, todo: str | None
) -> subprocess.CompletedProcess[str]:
    """Run the actual script on explicitly selected local documents.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory containing the CLI input files.
    registry : str or None
        Registry contents; None leaves that file absent.
    todo : str or None
        TODO contents; None leaves that file absent.

    Returns
    -------
    subprocess.CompletedProcess[str]
        Actual exit status and captured UTF-8 terminal output.

    Raises
    ------
    subprocess.TimeoutExpired
        If the child command exceeds twenty seconds.
    """
    registry_path = tmp_path / "registry.json"
    todo_path = tmp_path / "TODO.md"
    if registry is not None:
        registry_path.write_text(registry, encoding="utf-8")
    if todo is not None:
        todo_path.write_text(todo, encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            "-B",
            str(COMMAND),
            "--registry",
            str(registry_path),
            "--todo",
            str(todo_path),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )


def test_public_parsers_preserve_complete_card_identity() -> None:
    """Check exact multisegment keys through both documented parser APIs."""
    identifier = "GIT-MESSAGE-RAW"
    held = parse_registry(registry_text(**{identifier: "DONE"}))
    shown = parse_projection(todo_text(row(identifier, "DONE")))
    assert held == shown == {identifier: "DONE"}


def test_passes_when_the_two_agree(tmp_path: Path) -> None:
    """Confirm single-segment compatibility through the real CLI.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"OPS-01": "BLOCKED_DECISION"}),
        todo_text(row("OPS-01", "BLOCKED_DECISION")),
    )
    assert result.returncode == 0
    assert result.stdout == "TODO lane and execution registry agree\n"
    assert result.stderr == ""


def test_admits_three_segment_identifier(tmp_path: Path) -> None:
    """Accept an existing three-segment task without renaming its ID.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"GIT-MESSAGE-RAW": "DONE"}),
        todo_text(row("GIT-MESSAGE-RAW", "DONE")),
    )
    assert result.returncode == 0
    assert result.stdout == "TODO lane and execution registry agree\n"
    assert result.stderr == ""


def test_admits_additional_alphanumeric_segments(tmp_path: Path) -> None:
    """Accept repeated nonempty uppercase alphanumeric segments.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    card = "PIPELINE-BUILD2-RAW-09"
    result = run_checker(
        tmp_path, registry_text(**{card: "WAITING"}), todo_text(row(card, "WAITING"))
    )
    assert result.returncode == 0
    assert result.stderr == ""


def test_fails_and_names_each_disagreement(tmp_path: Path) -> None:
    """Report the full multisegment ID when its projected state drifts.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"GIT-MESSAGE-RAW": "DONE"}),
        todo_text(row("GIT-MESSAGE-RAW", "WAITING")),
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert (
        result.stderr == "GIT-MESSAGE-RAW: table says WAITING, registry says DONE\n"
        "1 card(s) disagree between the TODO lane and the registry\n"
    )


def test_reports_a_card_the_table_never_projects(tmp_path: Path) -> None:
    """Report a missing multisegment projection row.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, registry_text(**{"GIT-MESSAGE-RAW": "DONE"}), todo_text(""))
    assert result.returncode == 1
    assert "GIT-MESSAGE-RAW: registry holds DONE but the table has no row" in result.stderr


def test_reports_a_row_for_a_card_that_does_not_exist(tmp_path: Path) -> None:
    """Report an extra multisegment row using its exact ID.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, registry_text(), todo_text(row("OLD-RETIRED-99", "DONE")))
    assert result.returncode == 1
    assert "OLD-RETIRED-99: shown as DONE but the registry has no such card" in result.stderr


def test_does_not_alias_a_single_segment_prefix(tmp_path: Path) -> None:
    """Keep a longer ID distinct from a shorter valid prefix.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"GIT-MESSAGE": "DONE"}),
        todo_text(row("GIT-MESSAGE-RAW", "DONE")),
    )
    assert result.returncode == 1
    assert "GIT-MESSAGE: registry holds DONE but the table has no row" in result.stderr
    assert "GIT-MESSAGE-RAW: shown as DONE but the registry has no such card" in result.stderr


def test_ignores_a_card_id_mentioned_in_prose(tmp_path: Path) -> None:
    """Prevent surrounding prose from substituting for a status row.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, registry_text(**{"OPS-01": "DONE"}), todo_text(""))
    assert result.returncode == 1
    assert "OPS-01: registry holds DONE but the table has no row" in result.stderr


def test_ignores_an_unmarked_status_row(tmp_path: Path) -> None:
    """Read status rows only inside the ordered marker pair.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    text = row("GIT-MESSAGE-RAW", "DONE") + "\n" + todo_text("")
    result = run_checker(tmp_path, registry_text(**{"GIT-MESSAGE-RAW": "DONE"}), text)
    assert result.returncode == 1
    assert "GIT-MESSAGE-RAW: registry holds DONE but the table has no row" in result.stderr


def test_refuses_a_lane_without_start_marker(tmp_path: Path) -> None:
    """Refuse a document missing the opening registry marker.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, registry_text(), todo_text("").replace(START_MARKER, ""))
    assert result.returncode != 0
    assert "missing an ordered pair of registry markers" in result.stderr
    assert "agree" not in result.stdout


def test_refuses_a_lane_without_end_marker(tmp_path: Path) -> None:
    """Refuse a document missing the closing registry marker.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, registry_text(), todo_text("").replace(END_MARKER, ""))
    assert result.returncode != 0
    assert "missing an ordered pair of registry markers" in result.stderr


def test_refuses_reversed_markers(tmp_path: Path) -> None:
    """Refuse a closing marker that precedes its opening marker.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, registry_text(), f"{END_MARKER}\n{START_MARKER}\n")
    assert result.returncode != 0
    assert "missing an ordered pair of registry markers" in result.stderr


def test_says_so_rather_than_passing_quietly_when_absent(tmp_path: Path) -> None:
    """Distinguish absent private documents from verified agreement.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, None, None)
    assert result.returncode == 0
    assert result.stdout.startswith("not checked: ")
    assert "registry.json" in result.stdout and "TODO.md" in result.stdout
    assert "absent from this checkout" in result.stdout
    assert "agree" not in result.stdout
    assert result.stderr == ""


def test_reports_only_the_missing_registry(tmp_path: Path) -> None:
    """Name the absent registry when the TODO document exists.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, None, todo_text(""))
    assert result.returncode == 0
    assert "registry.json absent" in result.stdout
    assert "TODO.md" not in result.stdout


def test_reports_only_the_missing_todo(tmp_path: Path) -> None:
    """Name the absent TODO when the registry document exists.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, registry_text(), None)
    assert result.returncode == 0
    assert "TODO.md absent" in result.stdout
    assert "registry.json" not in result.stdout


def test_accepts_empty_task_lists(tmp_path: Path) -> None:
    """Accept matching empty task sets under the existing file contract.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, registry_text(), todo_text(""))
    assert result.returncode == 0
    assert result.stdout == "TODO lane and execution registry agree\n"


def test_refuses_non_object_registry(tmp_path: Path) -> None:
    """Refuse a registry whose root is an array.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, "[]", todo_text(""))
    assert result.returncode != 0
    assert "registry must be an object with a tasks list" in result.stderr


def test_refuses_non_list_tasks(tmp_path: Path) -> None:
    """Refuse a registry whose tasks field is not a list.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, '{"tasks": {}}', todo_text(""))
    assert result.returncode != 0
    assert "registry must be an object with a tasks list" in result.stderr


def test_refuses_non_object_task(tmp_path: Path) -> None:
    """Refuse a scalar where the task contract requires an object.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, '{"tasks": [3]}', todo_text(""))
    assert result.returncode != 0
    assert "every registry task needs a string id" in result.stderr


def test_refuses_missing_task_id(tmp_path: Path) -> None:
    """Refuse a task with no string ID.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, '{"tasks": [{"state": "DONE"}]}', todo_text(""))
    assert result.returncode != 0
    assert "every registry task needs a string id" in result.stderr


def test_refuses_missing_task_state(tmp_path: Path) -> None:
    """Refuse a task whose state is absent.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, '{"tasks": [{"id": "OPS-01"}]}', todo_text(""))
    assert result.returncode != 0
    assert "registry task OPS-01 needs a string state" in result.stderr


def test_refuses_non_string_state(tmp_path: Path) -> None:
    """Refuse a numeric task state instead of converting it to text.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, '{"tasks": [{"id": "OPS-01", "state": 3}]}', todo_text(""))
    assert result.returncode != 0
    assert "registry task OPS-01 needs a string state" in result.stderr


def test_refuses_malformed_json(tmp_path: Path) -> None:
    """Preserve nonzero failure for an undecodable registry.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(tmp_path, '{"tasks":', todo_text(""))
    assert result.returncode != 0
    assert "JSONDecodeError" in result.stderr
    assert "agree" not in result.stdout


def test_reports_the_drift_that_prompted_this_tool(tmp_path: Path) -> None:
    """Report each original three-card drift in stable ID order.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    held = registry_text(
        **{
            "OPS-01": "BLOCKED_DECISION",
            "AMB-A3": "BLOCKED_DECISION",
            "GRANT-01": "BLOCKED_DECISION",
        }
    )
    text = todo_text(
        "\n".join([row("OPS-01", "READY"), row("AMB-A3", "WAITING"), row("GRANT-01", "WAITING")])
    )
    result = run_checker(tmp_path, held, text)
    assert result.returncode == 1
    assert (
        result.stderr == "AMB-A3: table says WAITING, registry says BLOCKED_DECISION\n"
        "GRANT-01: table says WAITING, registry says BLOCKED_DECISION\n"
        "OPS-01: table says READY, registry says BLOCKED_DECISION\n"
        "3 card(s) disagree between the TODO lane and the registry\n"
    )


def test_does_not_admit_leading_hyphen(tmp_path: Path) -> None:
    """Reject a leading separator as a row for the real ID.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"GIT-MESSAGE-RAW": "DONE"}),
        todo_text(row("-GIT-MESSAGE-RAW", "DONE")),
    )
    assert result.returncode == 1
    assert (
        result.stderr == "GIT-MESSAGE-RAW: registry holds DONE but the table has no row\n"
        "1 card(s) disagree between the TODO lane and the registry\n"
    )


def test_does_not_admit_trailing_hyphen(tmp_path: Path) -> None:
    """Reject a trailing separator as a row for the real ID.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"GIT-MESSAGE-RAW": "DONE"}),
        todo_text(row("GIT-MESSAGE-RAW-", "DONE")),
    )
    assert result.returncode == 1
    assert (
        result.stderr == "GIT-MESSAGE-RAW: registry holds DONE but the table has no row\n"
        "1 card(s) disagree between the TODO lane and the registry\n"
    )


def test_does_not_admit_empty_segment(tmp_path: Path) -> None:
    """Reject an empty interior ID segment.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"GIT-MESSAGE-RAW": "DONE"}),
        todo_text(row("GIT-MESSAGE--RAW", "DONE")),
    )
    assert result.returncode == 1
    assert (
        result.stderr == "GIT-MESSAGE-RAW: registry holds DONE but the table has no row\n"
        "1 card(s) disagree between the TODO lane and the registry\n"
    )


def test_does_not_admit_lowercase_segment(tmp_path: Path) -> None:
    """Reject lowercase letters without casefolding an ID.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"GIT-MESSAGE-RAW": "DONE"}),
        todo_text(row("GIT-message-RAW", "DONE")),
    )
    assert result.returncode == 1
    assert (
        result.stderr == "GIT-MESSAGE-RAW: registry holds DONE but the table has no row\n"
        "1 card(s) disagree between the TODO lane and the registry\n"
    )


def test_does_not_admit_spaced_segment(tmp_path: Path) -> None:
    """Reject whitespace inside an ID instead of joining fragments.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the command's actual UTF-8 input files.
    """
    result = run_checker(
        tmp_path,
        registry_text(**{"GIT-MESSAGE-RAW": "DONE"}),
        todo_text(row("GIT-MESSAGE RAW", "DONE")),
    )
    assert result.returncode == 1
    assert (
        result.stderr == "GIT-MESSAGE-RAW: registry holds DONE but the table has no row\n"
        "1 card(s) disagree between the TODO lane and the registry\n"
    )
