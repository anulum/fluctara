# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Command-line evidence artefact tests
"""An evidence artefact is written whole, mode 0600, and never over anything already there.

Every case uses the real file system under the test's directory: a written artefact, a
dangling link at the artefact or temporary path, and a name the file system cannot hold
for the temporary file.
"""

from __future__ import annotations

import errno
import json
import stat
from pathlib import Path

import pytest

from fluctara.cli.artefacts import new_artefact_path, write_json_atomic


def test_an_artefact_is_written_whole_and_private(tmp_path: Path) -> None:
    """The artefact holds the sorted JSON, is mode 0600 and leaves no temporary file."""
    artefact = new_artefact_path(str(tmp_path / "receipts" / "receipt.json"))
    write_json_atomic(artefact, {"b": 2, "a": 1})
    assert (
        artefact.read_text(encoding="utf-8")
        == json.dumps({"a": 1, "b": 2}, indent=2, sort_keys=True) + "\n"
    )
    assert stat.S_IMODE(artefact.stat().st_mode) == 0o600
    assert stat.S_IMODE(artefact.parent.stat().st_mode) == 0o700
    assert [path.name for path in artefact.parent.iterdir()] == ["receipt.json"]


@pytest.mark.parametrize("linked", ["artefact", "temporary file"])
def test_a_dangling_link_is_refused_up_front_and_left_alone(tmp_path: Path, linked: str) -> None:
    """A link that points nowhere still counts as existing, for the check and the writer."""
    artefact = tmp_path / "receipt.json"
    link = artefact if linked == "artefact" else tmp_path / ".receipt.json.tmp"
    link.symlink_to(tmp_path / "nowhere")
    message = f"refusing to overwrite evidence artefact: {artefact}"
    with pytest.raises(RuntimeError, match=message):
        new_artefact_path(str(artefact))
    with pytest.raises(RuntimeError, match=message):
        write_json_atomic(artefact, {"a": 1})
    assert link.is_symlink() and link.readlink() == tmp_path / "nowhere"
    assert [path.name for path in tmp_path.iterdir()] == [link.name]


def test_a_temporary_file_that_cannot_be_created_creates_nothing(tmp_path: Path) -> None:
    """When the temporary file cannot be created, the error surfaces and nothing is left.

    A 252-character name fits the usual 255-byte limit, but its ``.<name>.tmp`` file
    does not, so the exclusive create fails before any file exists.
    """
    artefact = tmp_path / ("r" * 247 + ".json")
    with pytest.raises(OSError) as raised:
        write_json_atomic(artefact, {"a": 1})
    assert raised.value.errno == errno.ENAMETOOLONG
    assert list(tmp_path.iterdir()) == []


def test_failed_serialisation_leaves_no_artefact_and_allows_retry(tmp_path: Path) -> None:
    """A partial JSON document must never be published or block the next attempt."""
    path = tmp_path / "receipt.json"
    with pytest.raises(TypeError):
        write_json_atomic(path, {"a": 1, "b": object()})
    assert list(tmp_path.iterdir()) == []
    write_json_atomic(path, {"complete": True})
    assert json.loads(path.read_text()) == {"complete": True}
