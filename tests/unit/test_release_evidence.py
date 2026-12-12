# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Release evidence publication boundaries
"""Exercise the release command with real declarations before assembling any archive."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tools.release_evidence import main
from tools.release_lifecycle import main as lifecycle


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["--pair", "a", "v"],
        ["--no-public-advisories", "--schemas", "."],
        ["--pair", "a", "v", "--no-public-advisories"],
    ],
)
def test_publication_requires_one_explicit_choice(tmp_path: Path, options: list[str]) -> None:
    """Require a reviewed disposition and the right schema options before opening inputs."""
    output = tmp_path / "evidence.zip"
    with pytest.raises(SystemExit) as error:
        main(["web", "v0.3.3", ".", ".", "missing.json", str(output), *options])
    assert error.value.code == 2
    assert not output.exists()


def test_mismatched_lifecycle_never_enters_archive(tmp_path: Path) -> None:
    """Reject cross-product reuse, stale tags, missing events and altered support policy."""
    record = tmp_path / "web.json"
    output = tmp_path / "evidence.zip"
    lifecycle(
        [
            "web",
            "v0.3.3",
            "2026-12-09T18:49:48Z",
            str(record),
            "--replacement",
            "v0.3.2",
            "2026-12-09T18:54:35Z",
            "2026-12-09T18:54:35Z",
        ]
    )
    args = [".", ".", str(record), str(output), "--no-public-advisories"]
    for product, tag in [("api", "v0.3.3"), ("web", "v0.3.4")]:
        with pytest.raises(ValueError, match="does not match"):
            main([product, tag, *args])
    doc = json.loads(record.read_bytes())
    doc["definitions"]["support"][0]["description"] = ""
    record.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    with pytest.raises(ValueError, match="does not match"):
        main(["web", "v0.3.3", *args])
    doc["events"].clear()
    record.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="Expected a release"):
        main(["web", "v0.3.3", *args])
    assert not output.exists()
