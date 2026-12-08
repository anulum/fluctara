# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The manual's llms.txt is current, complete and limited to the manual

"""docs/manual/llms.txt indexes every manual page once, and nothing outside the manual."""

from __future__ import annotations

import re
import runpy
import shutil
from pathlib import Path

import pytest
import yaml
from tools import manual_llms_txt as tool

ROOT = Path(__file__).parents[2]


def _nav_paths() -> list[str]:
    """Return every page path the MkDocs navigation names.

    Returns
    -------
    list of str
        Markdown paths relative to ``docs/manual``, depth-first.
    """
    nav = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))["nav"]
    return [path for _, pages in tool._sections(nav) for _, path in pages]


def test_the_committed_index_equals_a_fresh_generation() -> None:
    """The file in the repository is exactly what the generator writes now."""
    committed = (ROOT / tool.OUTPUT_RELATIVE_PATH).read_text(encoding="utf-8")
    assert committed == tool.generate(ROOT)


def test_every_manual_page_is_listed_once_and_nothing_else() -> None:
    """Each navigation page has one entry, every link is a manual source, none other."""
    text = (ROOT / tool.OUTPUT_RELATIVE_PATH).read_text(encoding="utf-8")
    links = re.findall(r"^- \[[^\]]+\]\((\S+?)\)", text, re.M)
    assert all(link.startswith(tool.SOURCE_URL) for link in links)
    paths = [link.removeprefix(tool.SOURCE_URL) for link in links]
    assert paths == _nav_paths()
    assert len(paths) == len(set(paths))
    assert all((ROOT / "docs/manual" / path).is_file() for path in paths)


def test_first_sentence_skips_comments_headings_lists_and_markup() -> None:
    """Licence comments, headings and lists are skipped; links keep their text."""
    page = (
        "<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->\n"
        "# Title\n\n- a list\n\n"
        "Fluctara **computes** a [protocol](x.md). It then scores it.\n"
    )
    assert tool.first_sentence(page) == "Fluctara computes a protocol."
    assert tool.first_sentence("# Only a heading\n\n| a | table |\n") == ""


def test_check_fails_on_a_stale_index_and_passes_after_writing(tmp_path: Path) -> None:
    """``--check`` returns 1 for a stale file and 0 once the file is regenerated."""
    shutil.copy(ROOT / "mkdocs.yml", tmp_path / "mkdocs.yml")
    shutil.copytree(ROOT / "docs/manual", tmp_path / "docs/manual")
    target = tmp_path / tool.OUTPUT_RELATIVE_PATH
    target.write_text("# stale\n", encoding="utf-8")
    assert tool.main(["--check", "--root", str(tmp_path)]) == 1
    assert tool.main(["--root", str(tmp_path)]) == 0
    assert tool.main(["--check", "--root", str(tmp_path)]) == 0


def test_a_navigation_page_that_does_not_exist_is_an_error(tmp_path: Path) -> None:
    """The generator refuses a navigation entry without a page."""
    (tmp_path / "docs/manual").mkdir(parents=True)
    (tmp_path / "mkdocs.yml").write_text(
        "site_name: X\ndocs_dir: docs/manual\nnav:\n  - Home: missing.md\n", encoding="utf-8"
    )
    with pytest.raises(FileNotFoundError):
        tool.generate(tmp_path)


def test_nested_navigation_sections_are_flattened_depth_first(tmp_path: Path) -> None:
    """Pages below a sub-section join their top-level section in navigation order."""
    docs = tmp_path / "docs/manual"
    (docs / "a").mkdir(parents=True)
    for name in ("one.md", "a/two.md", "a/three.md"):
        (docs / name).write_text(f"# T\n\nPage {name} explains it.\n", encoding="utf-8")
    (tmp_path / "mkdocs.yml").write_text(
        "site_name: X\ndocs_dir: docs/manual\nnav:\n"
        "  - Section:\n    - One: one.md\n    - Deeper:\n      - Two: a/two.md\n"
        "      - Three: a/three.md\n",
        encoding="utf-8",
    )
    text = tool.generate(tmp_path)
    assert re.findall(r"\]\(\S+/docs/manual/(\S+?)\)", text) == ["one.md", "a/two.md", "a/three.md"]
    assert "- [Two](" in text and ": Page a/two.md explains it." in text


def test_the_module_runs_as_a_script(monkeypatch: pytest.MonkeyPatch) -> None:
    """``python tools/manual_llms_txt.py --check`` exits 0 on the committed tree."""
    monkeypatch.setattr("sys.argv", ["manual_llms_txt.py", "--check"])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(ROOT / "tools/manual_llms_txt.py"), run_name="__main__")
    assert raised.value.code == 0
