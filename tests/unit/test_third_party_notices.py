# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every file with material by others is credited in NOTICE.md
"""Every file that contains material by others is credited in ``NOTICE.md`` and ``REUSE.toml``.

``REUSE.toml`` states the licence of a file and ``NOTICE.md`` names its source. The two are
compared in both directions, and the public pages are searched for the sentence that marks
adapted data, so a new data set cannot ship without its credit.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OWN_LICENCES = {"AGPL-3.0-or-later", "LicenseRef-Owner-Supplied-Emblem"}
"""Licences under which only the rightsholder's own work ships."""
ADAPTED = re.compile(r"(?:adapted|Data) under (?:<a [^>]+>)?CC BY|Reference sections adapted from")
"""The credit that the atlas pages and scripts carry where they embed adapted data."""
ROW = re.compile(r"^\| [^|]+ \| (?P<source>[^|]+) \| (?P<licence>[\w.-]+) \| (?P<files>[^|]+) \|$")


def _licence_ids(expression: str) -> set[str]:
    """Split an SPDX expression that joins licences with ``AND``."""
    return set(expression.split(" AND "))


def _credited() -> dict[str, set[str]]:
    """Return the licences that ``NOTICE.md`` credits for each file."""
    credited: dict[str, set[str]] = {}
    for line in (ROOT / "NOTICE.md").read_text(encoding="utf-8").splitlines():
        row = ROW.match(line)
        if row and row["files"].startswith("`"):
            for path in re.findall(r"`([^`]+)`", row["files"]):
                credited.setdefault(path, set()).add(row["licence"])
    return credited


def _declared() -> dict[str, set[str]]:
    """Return the licences of others that ``REUSE.toml`` and the licence sidecars declare."""
    declared: dict[str, set[str]] = {}
    manifest = tomllib.loads((ROOT / "REUSE.toml").read_text(encoding="utf-8"))
    for annotation in manifest["annotations"]:
        others = _licence_ids(annotation["SPDX-License-Identifier"]) - OWN_LICENCES
        paths = annotation["path"]
        for path in [paths] if isinstance(paths, str) else paths:
            if others and not path.startswith("LICENSES/"):
                declared[path] = others
    tag = "SPDX-" + "License-Identifier: "
    for sidecar in (ROOT / "tests" / "fixtures").rglob("*.license"):
        lines = sidecar.read_text(encoding="utf-8").splitlines()
        expression = next(line.partition(tag)[2] for line in lines if tag in line)
        others = _licence_ids(expression) - OWN_LICENCES
        if others:
            declared[sidecar.with_suffix("").relative_to(ROOT).as_posix()] = others
    return declared


def test_the_notice_credits_exactly_the_files_under_other_licences() -> None:
    """A file that is relicensed, added or removed must change both records."""
    assert _credited() == _declared()


def test_every_credited_file_and_licence_text_exists() -> None:
    """A credit names a file that ships, under a licence whose text ships."""
    credited = _credited()
    assert credited
    for path, licences in credited.items():
        assert (ROOT / path).is_file(), path
        for licence in licences:
            assert (ROOT / "LICENSES" / f"{licence}.txt").is_file(), licence


def test_every_page_that_embeds_adapted_data_is_credited() -> None:
    """Style sheets carry the page header but no data, so they are not searched."""
    credited = _credited()
    marked = [
        path.relative_to(ROOT).as_posix()
        for folder in ("docs/site/js", "docs/site/human-holonomic-atlas", "scripts/atlas")
        for path in sorted((ROOT / folder).rglob("*"))
        if path.is_file()
        and path.suffix != ".css"
        and ADAPTED.search(path.read_text(encoding="utf-8"))
    ]
    assert marked
    assert [path for path in marked if path not in credited] == []


def test_every_source_of_an_atlas_page_is_named_in_the_notice() -> None:
    """The identifiers in the header of each atlas source appear in the notice."""
    notice = (ROOT / "NOTICE.md").read_text(encoding="utf-8")
    for path in sorted((ROOT / "scripts" / "atlas").iterdir()):
        header = "\n".join(path.read_text(encoding="utf-8").splitlines()[:10])
        for doi in re.findall(r"\b10\.\d{4,}/[\w./-]*\w", header):
            assert doi in notice, (path.name, doi)
