# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Publish research viewers with the shared site shell
"""Render the web edition from the standalone Human Holonomic Atlas.

Run python -m tools.public_atlas_site after python scripts/sync_sensory_atlas.py.
Then regenerate the sitemap. The public shell uses same-origin external assets.
Keep the separate downloadable HTML self-contained and hash-pinned.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from scripts.build_sensory_atlas import (
    PACK,
    PAGES,
    SECTIONS,
    SENSORY,
    SITE,
    sections_script,
    whole_body,
)

from tools.public_site_shell import BASE_URL, footer, navigation, page_head

ROUTE = "human-holonomic-atlas"
DESCRIPTIONS = {
    "index": (
        "Choose a structure of a female or male reference body and see what is known about it, "
        "with sources, licences and uncertainty."
    ),
    "body": (
        "Explore transverse sections of female and male reference anatomy, rotate sampled "
        "contours and locate individual structures."
    ),
    "conditions": (
        "Compare the effects of hydration and temperature on modelled tissue properties and "
        "review local measurements."
    ),
    "motion": (
        "Compare reference landmarks, observed motion and model predictions across phases in "
        "a common three-dimensional frame."
    ),
    "cohort": (
        "Compare rigid and local predictions on held-out landmarks across scan pairs and "
        "inspect cases excluded from the paired comparison."
    ),
    "interior": (
        "Explore predicted changes in segmented organ volumes, slice by slice, with the local "
        "motion viewer."
    ),
    "validation": (
        "Compare predicted and observed phase boundaries using distances on a shared physical grid."
    ),
    "review": (
        "Review local CT surface distances between a proposed organ mask and its reference "
        "without uploading a personal scan."
    ),
}


def standalone_download(source: str) -> str:
    """A single download has no sibling pages. Keep scripts and section data verbatim."""
    markup, marker, scripts = source.partition("<script")
    markup, count = re.subn(
        r'<p class="atlas-save"><a [^>]* download="[^"]+">[^<]*</a></p>',
        '<p class="atlas-save">This viewer works offline. Other pages need a connection.</p>',
        markup,
    )
    if count != 1:
        raise ValueError("Expected one atlas download link")
    markup = markup.replace('href="./', f'href="{BASE_URL}/{ROUTE}/')
    return markup + marker + scripts


def render(name: str) -> dict[Path, str]:
    """Keep the original article, tools and source references inside the site navigation."""
    source = (SITE / name).read_text(encoding="utf-8")
    key = Path(name).stem
    canonical = f"{BASE_URL}/{ROUTE}/" + ("" if key == "index" else name)
    title = source.split("<title>")[1].split("</title>")[0]
    if key == "index":
        css = (SITE / "atlas.css").read_text(encoding="utf-8")
        js = (SITE / "atlas.js").read_text(encoding="utf-8")
        article = source.split("<body>")[1].split("</body>")[0]
    else:
        css = source.split("<style>")[1].split("</style>")[0]
        js = source.split("<script>")[1].split("</script>")[0]
        article = source.split("<body>")[1].split("<script>")[0]
    # The public page parses its controls before the deferred viewer attaches
    # handlers. A file change during that window cannot be replayed safely.
    controls = {
        "conditions": ("specimenKind",),
        "motion": ("moFile",),
        "cohort": ("file", "load"),
        "validation": ("file", "load"),
        "interior": ("file", "load"),
        "review": ("file", "load"),
    }
    for control in controls.get(key, ()):
        marker = f'id="{control}"'
        article = article.replace(marker, f"{marker} disabled", 1)
        js += f'\ndocument.getElementById("{control}").disabled = false;'
    result = {}
    scripts = [f"atlas-{key}.js"]
    if key == "body":
        pack = (SITE / PACK).read_text(encoding="utf-8")
        source = whole_body(source, pack)
        article = article.replace(SECTIONS, "")
        scripts.insert(0, "atlas-body-sections.js")
        result[Path("js") / scripts[0]] = sections_script(pack)
    if " download=" in article:
        target = f"offline/{name}.txt"
        article = article.replace(f'href="./{name}" download=', f'href="./{target}" download=')
        result[Path(ROUTE) / target] = standalone_download(source)
    article = article.replace(f'href="{SENSORY}"', 'href="../sensory/"')
    article = article.replace("<main", '<div class="atlas-page"').replace("</main>", "</div>")
    article = re.sub(r"<button(?![^>]*\btype=)", '<button type="button"', article)
    if key in {"body", "conditions"}:
        article = article.replace("<h2>", "<h1>", 1).replace("</h2>", "</h1>", 1)
    head = page_head(
        title,
        DESCRIPTIONS[key],
        canonical,
        1,
        marker="<!-- generated-by: fluctara-research-atlas-v1 -->",
        extra_stylesheet=f"atlas-{key}.css",
        extra_scripts=tuple(scripts),
    )
    head = head.replace("</head>", '<link rel="stylesheet" href="../css/atlas-theme.css">\n</head>')
    if key == "review":
        head = head.replace("index,follow,max-image-preview:large", "noindex,follow")
        head = re.sub(r'<link rel="(?:canonical|alternate" hreflang=)[^>]*>', "", head)
        head = re.sub(r'<script type="application/ld\+json">.*?</script>', "", head, flags=re.S)
        head = head.replace("</head>", '<meta name="referrer" content="no-referrer">\n</head>')
    head = "\n".join(line.rstrip() for line in head.splitlines())
    header = source.split("<!--", 1)[1].split("-->", 1)[0].strip()
    result[Path(ROUTE) / name] = "\n".join(
        [
            head,
            f"<!-- {header} -->",
            navigation(f"/{ROUTE}/" if key == "index" else ""),
            '<main id="main-content" class="atlas-workspace">',
            article,
            footer(1, canonical).rstrip(),
            "",
        ]
    )
    # Map standalone document selectors to the embedded research workspace.
    css = re.sub(r"\bhtml body\b|\bbody\b", ":scope", css)
    css = re.sub(r"\bmain\b", ".atlas-page", css)
    css = css.replace(":root", ":scope")
    result[Path("css") / f"atlas-{key}.css"] = (
        f"/* {header} */\n"
        "main.atlas-workspace { position:relative; z-index:1; margin-top:var(--nav-height); }\n"
        "@scope (.atlas-workspace) {\n"
        "section { padding:0; }\n"
        # The site clears every margin. The viewers rely on those of the browser.
        "p, dl { margin-block:1em; }\nh2 { margin-block:.83em; }\nh3 { margin-block:1em; }\n"
        + css
        + "\n}\n"
    )
    result[Path("js") / f"atlas-{key}.js"] = f"/* {header} */\n{js.rstrip()}\n"
    return result


def main() -> None:
    """Write or check only the generated files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=Path("docs/site"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name in PAGES:
        for relative, text in render(name).items():
            path = args.site / relative
            if path.is_file() and path.read_text(encoding="utf-8") == text:
                continue
            if args.check:
                parser.error(f"Stale public atlas page {relative}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
