# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproducible offline atlas
"""Build a local, self-contained Human Holonomic Atlas from a trusted checkout.

python scripts/build_sensory_atlas.py atlas.zip --app-atlas PATH_TO_APP_ATLAS

The optional comparison directory can also be the app's exported
out/human-holonomic-atlas directory. Bundle only the eight named research
pages. No medical images, reports, device settings or server are required.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import zipfile
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from scripts.generated_header import dated_output
else:
    # A direct invocation adds scripts/ to the import path. A launcher
    # using run_path from the repository root keeps the package path.
    try:
        from generated_header import dated_output
    except ModuleNotFoundError:
        from scripts.generated_header import dated_output

SITE = Path(__file__).resolve().parent / "atlas"
#: The 3D body as a standalone copy names it. The website and the application use their own page.
SENSORY = "https://fluctara.com/sensory/"
#: Every page with its name in the menu, which is also its heading.
MENU = (
    ("index.html", "Overview"),
    ("body.html", "Whole-body sections"),
    ("conditions.html", "Hydration and temperature"),
    ("motion.html", "Motion across phases"),
    ("interior.html", "Organ motion by slice"),
    ("validation.html", "Motion against phase masks"),
    ("cohort.html", "Landmark error by scan pair"),
    ("review.html", "CT surface review"),
)
PAGES = tuple(name for name, _ in MENU)
#: Both reference bodies as outlines. build_sensory_sections.py writes the file.
PACK = "body-sections.json"
#: The pages from here on open a report of the reader. The menu names them as a group.
FIRST_TOOL = "interior.html"
MENU_START = '<nav class="atlas-menu" aria-label="Human Holonomic Atlas">'


def replace_one(text: str, before: str, after: str) -> str:
    """Stop if a source template changes under the offline conversion."""
    if text.count(before) != 1:
        raise ValueError(f"Expected one atlas marker: {before}")
    return text.replace(before, after)


def apply_menu(page: str, current: str) -> str:
    """Write the one menu of the atlas into a page and mark the page that is open."""
    links = "".join(f'<a href="./{name}">{label}</a>' for name, label in MENU)
    first = f'<a href="./{FIRST_TOOL}">'
    links = replace_one(links, first, f"<span>Research tools</span>{first}")
    links = replace_one(links, f'"./{current}"', f'"./{current}" aria-current="page"')
    before, found, rest = page.partition(MENU_START)
    if not found or MENU_START in rest:
        raise ValueError(f"Expected one atlas menu in {current}")
    return f"{before}{MENU_START}{links}{rest[rest.index('</nav>') :]}"


def digest(content: str) -> str:
    """Return the browser's CSP hash for one inline block."""
    return "sha256-" + base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()


def app_index(site: Path, page: str) -> str:
    """Inline the website assets in the same order as the Devices entry point."""
    css = (site / "atlas.css").read_text(encoding="utf-8")
    # The downloadable viewer must never request the website's font.
    before, font = css.split("/* Web display face */")
    css = before + font[font.index("/* Atlas index */") :]
    page = replace_one(page, "font-src 'self'; ", "")
    js = (site / "atlas.js").read_text(encoding="utf-8")
    page = replace_one(page, '<link rel="stylesheet" href="./atlas.css">', f"<style>{css}</style>")
    page = replace_one(page, '<script src="./atlas.js" defer></script>', "")
    page = replace_one(page, "</main>", f"</main><script>{js}</script>")
    for tag, block in (("style", css), ("script", js)):
        page = replace_one(page, f"{tag}-src 'self'", f"{tag}-src '{digest(block)}'")
    page = replace_one(page, 'href="/sensory/"', 'href="/devices"')
    return replace_one(
        page,
        "<span>Research atlas</span>",
        '<a href="./index.html" download="index.html">Save offline</a>',
    )


class PageLinks(HTMLParser):
    """Collect offline navigation separately from optional bibliography links."""

    def __init__(self) -> None:
        super().__init__()
        self.links: set[str] = set()
        self.policy = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Reject resource dependencies and unexpected archive targets."""
        values = dict(attrs)
        if tag == "meta" and values.get("http-equiv") == "Content-Security-Policy":
            self.policy = values.get("content") or ""
        if (
            "src" in values
            or "srcset" in values
            or tag in {"link", "iframe", "object", "embed", "base"}
        ):
            raise ValueError("Unexpected resource dependency")
        href = values.get("href")
        if not href or href.startswith(("#", "https://")):
            return
        target = href.removeprefix("./").partition("#")[0]
        if not href.startswith("./") or target not in PAGES:
            raise ValueError(f"Unknown offline link: {href}")
        if "download" not in values:
            self.links.add(target)


#: The place of the section pack in the body page. A standalone copy carries it here.
SECTIONS = '<script type="application/json" id="wpack"></script>'
#: The file that the application's body page loads instead.
APP_SECTIONS = "body-sections.js"


def whole_body(page: str, pack: str) -> str:
    """Put the section pack into a standalone copy of the body page."""
    return replace_one(page, SECTIONS, SECTIONS.replace("><", f">{pack.strip()}<"))


def sections_script(pack: str, *, target: Path | None = None, today: date | None = None) -> str:
    """Return the section pack as the script that the website and the application load."""
    return dated_output(target, today, lambda year: _sections(pack, year))


def _sections(pack: str, year: int) -> str:
    """Keep the source attribution independent of the file's ownership dates."""
    # REUSE-IgnoreStart
    return f"""// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–{year} Miroslav Šotek. All rights reserved.
// © Code 2020–{year} Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Outlines of the HuBMAP reference bodies
// Kristen Browne and Heidi Schlehlein (2026), HuBMAP 3D Reference Organ Set v1.10, CC BY 4.0.
// https://doi.org/10.48539/HBM637.DWBM.744 and https://doi.org/10.48539/HBM833.WZWN.425
// FLUCTARA selected, reoriented, cut, simplified, rounded and coloured the structures
// with scripts/build_sensory_sections.py.
/** Outlines of both bodies. scripts/atlas_sections.py describes the packed format. */
self.atlasSections=JSON.parse({json.dumps(pack.strip(), ensure_ascii=False)});
"""
    # REUSE-IgnoreEnd


APP_POLICY = '<script src="/ui-init.js"></script>'
"""The application's parser-blocking script that registers the default Trusted Types policy."""


def standalone_download(source: str, atlas_url: str) -> str:
    """A single download has no sibling pages. Keep scripts and section data verbatim."""
    markup, marker, scripts = source.partition("<script")
    markup, count = re.subn(
        r'<p class="atlas-save"><a [^>]* download="[^"]+">[^<]*</a></p>',
        '<p class="atlas-save">This viewer works offline. Other pages need a connection.</p>',
        markup,
    )
    if count != 1:
        raise ValueError("Expected one atlas download link")
    markup = markup.replace('href="./', f'href="{atlas_url}/')
    return markup + marker + scripts


def app_copy(page: str) -> str:
    """Load the application's Trusted Types policy before the first script of an app copy.

    The application enforces Trusted Types, so a page it serves registers the default policy
    before any of its own scripts run, whether they sit in the head or at the end of the body.
    Each page's own policy admits only its inline script by hash, so the copy also admits
    same-origin scripts, which the application's header policy admits already; the effective
    policy is therefore unchanged. The standalone site does not serve that script, so only
    the copies written into the application receive it. Links to the public 3D body lead to the
    Devices page of the application.
    """
    page = page.replace(f'href="{SENSORY}"', 'href="/devices"')
    if SECTIONS in page:
        # Only offer a download once both references have decoded successfully.
        page = replace_one(page, 'href="./body.html" download=', "hidden download=")
        page = replace_one(page, SECTIONS, f'<script src="./{APP_SECTIONS}"></script>')
    elif 'class="atlas-save"' in page:
        page = re.sub(r'href="(\./[a-z]+\.html)" download=', r'href="\1.txt" download=', page)
    first = page.index("<script")
    page = page[:first] + APP_POLICY + page[first:]
    return replace_one(page, "script-src 'sha256-", "script-src 'self' 'sha256-")


def app_downloads(pages: dict[str, str]) -> dict[str, str]:
    """Render single-file downloads before adding the hosted app policy."""
    copies: dict[str, str] = {}
    for name, source in pages.items():
        if 'class="atlas-save"' in source and SECTIONS not in source:
            copies[name + ".txt"] = standalone_download(
                source, "https://app.fluctara.com/human-holonomic-atlas"
            )
    return copies


def app_files(
    pages: dict[str, str], pack: str, *, directory: Path | None = None, today: date | None = None
) -> dict[str, str]:
    """Build the app and its downloads from the same pristine source pages."""
    copies = {name: app_copy(text) for name, text in pages.items()}
    target = directory / APP_SECTIONS if directory is not None else None
    copies[APP_SECTIONS] = sections_script(pack, target=target, today=today)
    copies.update(app_downloads(pages))
    return copies


def check_pages(pages: dict[str, str]) -> None:
    """Verify script and style integrity and a link to every other page on each page."""
    for name, page in pages.items():
        parser = PageLinks()
        parser.feed(page)
        parser.close()
        if parser.links | {name} != set(PAGES):
            raise ValueError(f"Incomplete menu in {name}")
        for tag in ("style", "script"):
            # The section pack lies before the script in a data block, which cannot run.
            rest = page.partition(f"<{tag}>")[2]
            block, end, after = rest.partition(f"</{tag}>")
            if not end or f"<{tag}>" in after or f"</{tag}>" in after:
                raise ValueError(f"Expected one inline {tag} in {name}")
            if f"{tag}-src '{digest(block)}'" not in parser.policy:
                raise ValueError(f"Stale {tag} policy in {name}")


def build(site: Path, app_atlas: Path | None = None, *, today: date | None = None) -> bytes:
    """Produce a deterministic archive after checking optional web/app parity."""
    pages = {p: (site / p).read_text(encoding="utf-8") for p in PAGES}
    pages["index.html"] = app_index(site, pages["index.html"])
    pack = (site / PACK).read_text(encoding="utf-8")
    if app_atlas is not None:
        for name, text in app_files(pages, pack, directory=app_atlas, today=today).items():
            if (app_atlas / name).read_text(encoding="utf-8") != text:
                raise ValueError(f"App atlas differs from the website: {name}")
    pages["body.html"] = whole_body(pages["body.html"], pack)
    pages["index.html"] = replace_one(
        pages["index.html"],
        '<a href="/devices">← FLUCTARA</a>',
        '<a href="./index.html">FLUCTARA</a>',
    )
    check_pages(pages)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, text in pages.items():
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(
                entry, text.encode(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    return output.getvalue()


def main() -> None:
    """Write to a new path only after all inputs pass and print the ZIP checksum."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--app-atlas", type=Path)
    args = parser.parse_args()
    payload = build(SITE, args.app_atlas)
    with args.output.open("xb") as out:
        out.write(payload)
    print(hashlib.sha256(payload).hexdigest(), " " + str(args.output))


if __name__ == "__main__":
    main()
