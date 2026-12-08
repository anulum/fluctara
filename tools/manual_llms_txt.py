# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — llms.txt for the manual, generated from the MkDocs navigation

"""Generate and check ``docs/manual/llms.txt``, the llms.txt index of the manual only.

The owner's decision of 2026-12-08: the public site keeps its AI-crawler block and its TDM
reservation, and an ``llms.txt`` describes the manual alone. The index follows the llms.txt
convention (a title, a one-line summary, then one link list per navigation section). Each entry
names a manual page from ``mkdocs.yml`` with the first sentence of that page. Links point at the
Markdown sources on the main branch, so the index needs no deployed site. ``--check`` fails when
the committed file differs from a fresh generation.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_RELATIVE_PATH = Path("docs/manual/llms.txt")
SOURCE_URL = "https://github.com/anulum/fluctara/blob/main/docs/manual/"
SUMMARY = (
    "The Fluctara manual: what the engine computes, how to install and run it, the theory and "
    "the native contracts behind it, and its API. Fluctara is a research-grade engine, not a "
    "cleared medical device."
)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_INLINE = re.compile(r"[*_`]|\[([^\]]*)\]\([^)]*\)")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")


def _sections(nav: list[Any]) -> Iterator[tuple[str, list[tuple[str, str]]]]:
    """Yield each top-level navigation section with its pages.

    A top-level page without children forms a section of its own.

    Parameters
    ----------
    nav : list
        The ``nav`` list of ``mkdocs.yml``.

    Yields
    ------
    tuple of (str, list of (str, str))
        The section title and its (page title, Markdown path) pairs, depth-first.
    """
    for item in nav:
        ((title, value),) = item.items()
        if isinstance(value, str):
            yield str(title), [(str(title), value)]
        else:
            yield str(title), list(_pages(value))


def _pages(items: list[Any]) -> Iterator[tuple[str, str]]:
    """Yield (title, path) for every page under a navigation subtree.

    Parameters
    ----------
    items : list
        A navigation subtree.

    Yields
    ------
    tuple of (str, str)
        The page title and its Markdown path.
    """
    for item in items:
        ((title, value),) = item.items()
        if isinstance(value, str):
            yield str(title), value
        else:
            yield from _pages(value)


def first_sentence(markdown: str) -> str:
    """Return the first sentence of a page's first prose paragraph, as plain text.

    Parameters
    ----------
    markdown : str
        The page source.

    Returns
    -------
    str
        The sentence, or an empty string when the page has no prose paragraph.
    """
    for block in re.split(r"\n\s*\n", _COMMENT.sub("", markdown)):
        text = " ".join(line.strip() for line in block.strip().splitlines())
        if not text or text.startswith(("#", "|", "-", "*", ">", "```", "!!!", "<", "$$", "1.")):
            continue
        plain = _INLINE.sub(lambda m: m.group(1) or "", text)
        return _SENTENCE_END.split(plain, maxsplit=1)[0].strip()
    return ""


def generate(root: Path = REPOSITORY_ROOT) -> str:
    """Build the llms.txt text from ``mkdocs.yml`` and the manual pages.

    Parameters
    ----------
    root : pathlib.Path
        The repository root.

    Returns
    -------
    str
        The complete file text.

    Raises
    ------
    FileNotFoundError
        If the navigation names a page that does not exist.
    """
    config = yaml.safe_load((root / "mkdocs.yml").read_text(encoding="utf-8"))
    docs = root / config["docs_dir"]
    lines = [f"# {config['site_name']} manual", "", f"> {SUMMARY}", ""]
    for section, pages in _sections(config["nav"]):
        lines += [f"## {section}", ""]
        for title, path in pages:
            text = (docs / path).read_text(encoding="utf-8")
            sentence = first_sentence(text)
            entry = f"- [{title}]({SOURCE_URL}{path})"
            lines.append(f"{entry}: {sentence}" if sentence else entry)
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Write or check ``docs/manual/llms.txt``.

    Parameters
    ----------
    argv : sequence of str, optional
        Command-line arguments; ``--check`` compares instead of writing.

    Returns
    -------
    int
        0 when written or current, 1 when the committed file is stale.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail when the file is stale")
    parser.add_argument("--root", type=Path, default=REPOSITORY_ROOT)
    args = parser.parse_args(argv)
    target = args.root / OUTPUT_RELATIVE_PATH
    text = generate(args.root)
    if args.check:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
        if current != text:
            print(f"{OUTPUT_RELATIVE_PATH} is stale; run python tools/manual_llms_txt.py")
            return 1
        print(f"{OUTPUT_RELATIVE_PATH} is current")
        return 0
    target.write_text(text, encoding="utf-8")
    print(f"wrote {OUTPUT_RELATIVE_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
