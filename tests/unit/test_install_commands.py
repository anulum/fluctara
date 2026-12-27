# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of the install commands that the project prints
"""No text of the project tells a reader to install ``fluctara`` from a package index.

The name is not registered there. A command that names it fails today, and it would install the
package of anybody who registers the name tomorrow.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
READ = ("src", "docs", "examples", "benchmarks", "validation", "deploy", "tools")
TEXT = {".cfg", ".md", ".py", ".rst", ".sh", ".toml", ".txt", ".yaml", ".yml"}
#: An installer, then the bare name: a path or an address before it names our own files.
FROM_AN_INDEX = re.compile(
    r"\b(?:pipx?3?|uv(?: pip)?|uv tool|poetry|conda)\s+(?:install|add)\b[^\n#;&|]*?"
    r"(?:\s|=)['\"]?fluctara(?=[\s'\"`\[=<>~!)]|$)"
)


#: The package with its optional parts, as only an installer reads it.
WITH_EXTRAS = re.compile(r"\bfluctara\[[a-z]")


def _texts() -> list[Path]:
    """List the texts that a reader or a user of the program can meet now.

    The change log is left out: it quotes what older releases printed.
    """
    below = [path for name in READ for path in (ROOT / name).rglob("*") if path.suffix in TEXT]
    pages = [path for path in ROOT.glob("*.md") if path.name != "CHANGELOG.md"]
    return sorted([*pages, *(path for path in below if path.is_file())])


def test_the_pattern_tells_an_index_from_our_own_files() -> None:
    """Commands that name the package are found, and commands that name files are not."""
    for command in (
        "pip install fluctara",
        "pip install 'fluctara[devices]'",
        'python -m pip install --upgrade "fluctara==0.5.0"',
        "uv pip install fluctara",
        "uv add fluctara",
    ):
        assert FROM_AN_INDEX.search(command), command
    for command in (
        "pip install -e '.[devices]'",
        "pip install ./fluctara",
        "pip install dist/fluctara-0.5.0-py3-none-any.whl",
        "git clone https://github.com/anulum/fluctara && pip install -e .",
    ):
        assert not FROM_AN_INDEX.search(command), command


def test_no_text_installs_the_unregistered_name() -> None:
    """The command for the optional packages names the source folder."""
    texts = _texts()
    assert ROOT / "src/fluctara/devices/extras.py" in texts
    found = [
        f"{path.relative_to(ROOT)}: {match.group()}"
        for path in texts
        for pattern in (FROM_AN_INDEX, WITH_EXTRAS)
        for match in pattern.finditer(path.read_text(encoding="utf-8"))
    ]
    assert found == []
