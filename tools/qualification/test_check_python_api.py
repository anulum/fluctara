# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Python public interface gate controls
"""Compare small packages in real Git repositories with the installed ``griffe``."""

import subprocess
from pathlib import Path

import pytest
from tools.check_python_api import REMOVALS, approved_removals, check, decide

_BASE = """def gain(sample):
    return 2 * sample


def mix(left, right):
    return right


class Filter:
    def reset(self):
        return None
"""
_ENTRY = '[[removed]]\nname = "{}"\nreason = "It gave invented values."\n'


def _commit(root: Path, files: dict[str, str]) -> None:
    """Write ``files`` and record the state of the whole folder."""
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.org"]
    for command in (["add", "."], [*identity, "commit", "--quiet", "--message", "state"]):
        subprocess.run(["git", *command], cwd=root, check=True)


def _repository(root: Path, change: dict[str, str]) -> Path:
    """Commit the base package, then a second commit with ``change``."""
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    package = {"src/sample/__init__.py": "", "src/sample/signal.py": _BASE}
    _commit(root, {**package, str(REMOVALS): "\n"})
    _commit(root, {"README.md": "Second state\n", **change})
    return root


@pytest.mark.parametrize(
    ("source", "removals", "status", "expected"),
    [
        (_BASE, "", 0, ""),
        (_BASE + "\n\ndef offset(sample):\n    return sample\n", "", 0, ""),
        (_BASE.split("class")[0], "", 1, "Filter: Public object was removed\n"),
        (
            _BASE.split("class")[0],
            _ENTRY.format("sample.signal.Filter"),
            0,
            "approved removal: sample.signal.Filter: It gave invented values.\n",
        ),
        (
            _BASE.split("    def reset")[0] + "    pass\n",
            _ENTRY.format("sample.signal.Filter"),
            1,
            "Filter.reset: Public object was removed\n",
        ),
        (
            _BASE.replace("gain(sample)", "gain(sample, offset)"),
            _ENTRY.format("sample.signal.gain"),
            1,
            "gain(offset): Parameter was added as required\n",
        ),
    ],
    ids=["same", "added", "removed", "approved", "another name", "changed, not removed"],
)
def test_only_an_approved_removal_passes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
    removals: str,
    status: int,
    expected: str,
) -> None:
    """Accept what the list names and nothing else."""
    change = {"src/sample/signal.py": source, str(REMOVALS): removals}
    assert check(_repository(tmp_path, change), "HEAD^", "sample") == status
    output = capsys.readouterr()
    finding = f"src/sample/signal.py:{output.err.split(':')[1]}: {expected}" if status else ""
    assert (output.out, output.err) == ("" if status else expected, finding)


def test_each_changed_parameter_needs_an_entry_of_its_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refuse a parameter that moved because an approved one left, until it is listed too."""
    shorter = _BASE.replace("mix(left, right)", "mix(right)")
    left, right = (_ENTRY.format(f"sample.signal.mix({name})") for name in ("left", "right"))
    for folder, removals, status in (("one", left, 1), ("both", left + right, 0)):
        change = {"src/sample/signal.py": shorter, str(REMOVALS): removals}
        assert check(_repository(tmp_path / folder, change), "HEAD^", "sample") == status
        output = capsys.readouterr()
        assert "approved removal: sample.signal.mix(left)" in output.out
        assert ("mix(right): Positional parameter was moved" in output.err) == bool(status)


def test_each_removed_base_class_needs_an_entry_of_its_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refuse a class that lost a base until every lost base is listed; the others may stay."""
    with_bases = _BASE + "\n\nclass Layer(ValueError, dict, Filter):\n    pass\n"
    entries = [_ENTRY.format(f"sample.signal.Layer({base})") for base in ("ValueError", "dict")]
    for folder, removals, status in (("one", entries[0], 1), ("both", "".join(entries), 0)):
        repository = _repository(tmp_path / folder, {"src/sample/signal.py": with_bases})
        shorter = with_bases.replace("ValueError, dict, Filter", "Filter")
        _commit(repository, {"src/sample/signal.py": shorter, str(REMOVALS): removals})
        assert check(repository, "HEAD^", "sample") == status
        output = capsys.readouterr()
        assert "approved removal: sample.signal.Layer(ValueError)" in output.out
        assert ("Base class was removed: [dict]" in output.err) == bool(status)


def test_a_comparison_that_did_not_finish_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown base gives no findings, which is not a pass."""
    assert check(_repository(tmp_path, {}), "no-such-revision", "sample") == 1
    assert "no-such-revision" in capsys.readouterr().err


def test_a_removed_package_and_an_unknown_line_are_read() -> None:
    """Name a removed package by its module path and refuse a line of another form."""
    line = "src/sample/audio/__init__.py:0: <module>: Public object was removed"
    accepted, errors = decide(1, f"{line}\n\nsomething else\n", {"sample.audio": "Unused."})
    assert accepted == ["sample.audio: Unused."]
    assert errors == ["cannot read: something else"]


def test_an_exit_status_without_findings_fails() -> None:
    """A tool that stops without a message, or passes with one, has checked nothing."""
    assert decide(1, "", {}) == ([], ["griffe exited 1 with 0 findings"])
    line = "src/sample/signal.py:0: gain: Public object was removed"
    assert decide(0, line, {"sample.signal.gain": "Unused."})[1] == [
        "griffe exited 0 with 1 findings"
    ]


@pytest.mark.parametrize(
    "document",
    [
        _ENTRY.format("a.b") * 2,
        '[[removed]]\nname = "a.b"\n',
        '[[removed]]\nname = "a.b"\nreason = " "\n',
    ],
    ids=["twice", "no reason", "blank reason"],
)
def test_each_entry_needs_one_reason(document: str) -> None:
    """Refuse a list that does not explain each name once."""
    with pytest.raises(ValueError, match=r"a\.b needs one entry with a reason"):
        approved_removals(document)
