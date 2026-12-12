#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Preview the dated changelog fragments

"""Render dated release notes without editing the changelog or staging files."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from operator import itemgetter
from pathlib import Path
from tempfile import TemporaryDirectory

_FRAGMENT_NAME = re.compile(r"[0-9]{8}_[a-z0-9]+(?:-[a-z0-9]+)*\.md")
_DATED_HEADING = re.compile(
    r"# ((?:Added|Changed|Deprecated|Removed|Fixed|Security)"
    r" \(([0-9]{4}-[0-9]{2}-[0-9]{2}) — (\S(?:[^\x00-\x1f]*\S)?)\))"
)
_MARKDOWN_HEADING = re.compile(r"^#{1,6} ", re.MULTILINE)
_UNRELEASED = re.compile(r"^## \[Unreleased\](\r?\n)", re.MULTILINE)


def _fragment_headings(folder: Path) -> list[str]:
    """Read one dated heading per fragment, sorted by date and filename."""
    records: list[tuple[date, str]] = []
    headings: set[str] = set()
    for path in sorted(folder.iterdir()):
        if path.name == "scriv.toml":
            continue
        if path.is_symlink() or not path.is_file() or not _FRAGMENT_NAME.fullmatch(path.name):
            raise ValueError(f"{path.name}: expected a YYYYMMDD_short-slug.md fragment")
        text = path.read_text(encoding="utf-8").lstrip()
        if text.startswith("<!--"):
            text = text.partition("\n-->")[2].lstrip("\n")
        header, _, body = text.partition("\n")
        match = _DATED_HEADING.fullmatch(header)
        if not match or not body.lstrip("\n").startswith("- ") or _MARKDOWN_HEADING.search(body):
            raise ValueError(
                f"{path.name}: expected one dated level-one category heading and a Markdown list"
            )
        heading, iso_date, _ = match.groups()
        try:
            fragment_date = date.fromisoformat(iso_date)
        except ValueError as error:
            raise ValueError(f"{path.name}: invalid calendar date {iso_date}") from error
        if path.name[:8] != iso_date.replace("-", ""):
            raise ValueError(f"{path.name}: filename and heading dates differ")
        if heading in headings:
            raise ValueError(f"{path.name}: duplicate heading {heading!r}")
        records.append((fragment_date, heading))
        headings.add(heading)
    return [heading for _, heading in sorted(records, key=itemgetter(0), reverse=True)]


def _scriv_sections(root: Path, config: str, headings: list[str]) -> str:
    """Provide Scriv with the exact heading order and verify the rendered sections."""
    with TemporaryDirectory(prefix="fluctara-changelog-") as directory:
        path = Path(directory) / "scriv.toml"
        path.write_text(
            f"{config}\ncategories = {json.dumps(headings, ensure_ascii=False)}\n", encoding="utf-8"
        )
        result = subprocess.run(
            [sys.executable, "-m", "scriv", "print", "--config", str(path)],
            cwd=root,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"Scriv exited with status {result.returncode}")
    sections = result.stdout.rstrip("\n")
    rendered_headings = re.findall(r"^### (.+)$", sections, re.MULTILINE)
    if rendered_headings != headings:
        raise ValueError("Scriv output did not contain the expected dated headings in order")
    return sections


def _render(root: Path) -> bytes:
    """Insert the pending sections after Unreleased in a byte-preserving preview."""
    folder = root / "changelog.d"
    config = (folder / "scriv.toml").read_text(encoding="utf-8")
    changelog = (root / "CHANGELOG.md").read_bytes()
    text = changelog.decode("utf-8")
    matches = list(_UNRELEASED.finditer(text))
    if len(matches) != 1:
        raise ValueError("CHANGELOG.md must have exactly one '## [Unreleased]' heading")
    headings = _fragment_headings(folder)
    if not headings:
        return changelog
    # Applying the preview and deleting its fragments are one release change.
    # Reject a pending fragment that already appears in the tracked changelog.
    existing = set(text.splitlines())
    if duplicates := [heading for heading in headings if f"### {heading}" in existing]:
        raise ValueError(f"CHANGELOG.md already contains a pending heading: {duplicates[0]}")
    sections = _scriv_sections(root, config, headings)
    anchor = matches[0]
    newline = anchor.group(1)
    tail = text[anchor.end() :]
    separator = newline if tail.startswith(newline) else newline * 2
    return (
        text[: anchor.end()] + newline + sections.replace("\n", newline) + separator + tail
    ).encode("utf-8")


def main() -> int:
    """Validate the current checkout or write a complete preview to standard output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="validate without printing the preview"
    )
    args = parser.parse_args()
    try:
        preview = _render(Path.cwd())
    except (OSError, ValueError) as error:
        print(f"Changelog preview failed: {error}", file=sys.stderr)
        return 1
    if args.check:
        print("Dated changelog fragments passed")
    else:
        sys.stdout.buffer.write(preview)
    return 0


if __name__ == "__main__":
    sys.exit(main())
