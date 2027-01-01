# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Browser accessibility checks for rendered documentation
"""Check representative published views in Chromium using a pinned axe script."""

from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser, Page, Route

ROUTES = {
    "manual": (
        "/",
        "/getting-started/overview/",
        "/theory/audio-synthesis/",
        "/theory/consciousness-gates/",
        "/theory/feature-reference/",
        "/theory/scpn/",
        "/api/acquisition/",
        "/api/privacy/",
        "/api/sdk/",
        "/userguide/configuration/",
        "/benchmarks/coverage/",
    ),
    "sphinx": (
        "/",
        "/api/acquisition.html",
        "/api/websockets.html",
        "/benchmarks/audio-generation.html",
        "/getting-started/first-session.html",
        "/userguide/cli.html",
        "/userguide/configuration.html",
    ),
    "site": ("/", "/accessibility.html", "/sensory/"),
}

# Readers open these surfaces on fluctara.com, whose privacy policy rules out remote fonts and
# scripts. The Sphinx reference is built for the repository only.
PUBLISHED = ("manual", "site")

# A page that carries no formula has nothing to wait for.
FORMULAS_QUERY = """async () => {
    const formulas = [...document.querySelectorAll(".arithmatex")];
    if (formulas.length) await window.MathJax?.startup?.promise;
    return formulas.filter(formula => !formula.querySelector("mjx-container")).length;
}"""

# Restore the desktop width before opening the next page.
VIEWPORT_WIDTHS = (320, 390, 1280)
# On resize the navigation fades in and the search overlay changes width.
VIEWPORT_LAYOUT = """async () => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
}"""
# Playwright polls a synchronous predicate. A Promise is truthy even when it resolves to false.
VIEWPORT_READY = """() => document.getAnimations().every(animation =>
    animation.playState !== "running" ||
    !Number.isFinite(animation.effect?.getComputedTiming().endTime)
)"""
OVERFLOW_QUERY = """() => {
    const root = document.documentElement;
    return root.scrollWidth - root.clientWidth;
}"""

AXE_QUERY = """() => window.axe.run({
    runOnly: {type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]},
    resultTypes: ["violations", "incomplete"]
})"""


class StaticDocsHandler(SimpleHTTPRequestHandler):
    """Serve only the selected rendered directory without request noise."""

    def log_message(self, format: str, *args: Any) -> None:
        """Silence the development server's access log."""


@contextmanager
def serve(directory: Path) -> Iterator[str]:
    """Serve a rendered tree on loopback for the duration of one check."""
    handler = partial(StaticDocsHandler, directory=directory)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


def _viewports(page: Page) -> dict[str, Any]:
    """Measure page width and check both the mobile and desktop navigation."""
    overflow: dict[str, int] = {}
    violations: list[dict[str, Any]] = []
    incomplete: list[dict[str, Any]] = []
    for width in VIEWPORT_WIDTHS:
        page.set_viewport_size({"width": width, "height": 900})
        page.evaluate(VIEWPORT_LAYOUT)
        page.wait_for_function(VIEWPORT_READY, timeout=10_000)
        overflow[str(width)] = page.evaluate(OVERFLOW_QUERY)
        if width in (VIEWPORT_WIDTHS[0], VIEWPORT_WIDTHS[-1]):
            findings = page.evaluate(AXE_QUERY)
            violations.extend(item | {"viewport_px": width} for item in findings["violations"])
            incomplete.extend(item | {"viewport_px": width} for item in findings["incomplete"])
    return {"overflow_px": overflow, "violations": violations, "incomplete": incomplete}


def audit(
    browser: Browser, directory: Path, routes: tuple[str, ...], axe: Path
) -> dict[str, dict[str, Any]]:
    """Check accessibility and page width using the rendered HTML and its built assets."""
    results: dict[str, dict[str, Any]] = {}
    with serve(directory) as origin:
        foreign: set[str] = set()

        def only_local(route: Route) -> None:
            """Keep the browser pass on the local build and note what it would have fetched."""
            if route.request.url.startswith(f"{origin}/"):
                route.continue_()
            else:
                foreign.add(route.request.url)
                route.abort()

        with browser.new_context(viewport={"width": VIEWPORT_WIDTHS[-1], "height": 900}) as context:
            context.route("**/*", only_local)
            page = context.new_page()
            for route in routes:
                foreign.clear()
                target = directory / route.removeprefix("/")
                if route.endswith("/"):
                    target /= "index.html"
                if not target.is_file():
                    raise FileNotFoundError(f"Expected rendered page at {target}")
                response = page.goto(origin + route, wait_until="load")
                if response is None or not response.ok:
                    raise RuntimeError(f"Failed to open rendered page {target}")
                unrendered = page.evaluate(FORMULAS_QUERY)
                page.evaluate(axe.read_text(encoding="utf-8"))
                results[route] = {
                    **_viewports(page),
                    "foreign_requests": sorted(foreign),
                    "unrendered_formulas": unrendered,
                }
    return results


def failures(result: dict[str, dict[str, dict[str, Any]]]) -> list[str]:
    """Name every accessibility violation and every page the public could not read as built.

    Parameters
    ----------
    result : dict[str, dict[str, dict[str, Any]]]
        The findings of :func:`audit` by surface and route.

    Returns
    -------
    list[str]
        One line for each finding that fails the check.
    """
    lines: list[str] = []
    for surface, routes in result.items():
        for route, findings in routes.items():
            page = f"{surface}{route}"
            lines += [
                f"{page} at {violation['viewport_px']}px: "
                f"{violation['id']} ({len(violation['nodes'])} nodes)"
                for violation in findings["violations"]
            ]
            for width, extra in findings["overflow_px"].items():
                if extra > 0:
                    lines.append(f"{page} at {width}px: page exceeds the viewport by {extra}px")
            if surface not in PUBLISHED:
                continue
            lines += [
                f"{page}: asks another host for {url}" for url in findings["foreign_requests"]
            ]
            if findings["unrendered_formulas"]:
                lines.append(f"{page}: {findings['unrendered_formulas']} formulas are not rendered")
    return lines


def main() -> int:
    """Audit each rendered surface and fail on any automated violations."""
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    for surface in ROUTES:
        parser.add_argument(f"--{surface}", type=Path, required=True)
    parser.add_argument("--axe", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    arguments = parser.parse_args()

    result = {}
    with sync_playwright() as playwright, playwright.chromium.launch() as browser:
        for surface, routes in ROUTES.items():
            result[surface] = audit(browser, getattr(arguments, surface), routes, arguments.axe)
    arguments.report.parent.mkdir(parents=True, exist_ok=True)
    arguments.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    found = failures(result)
    print(*found, sep="\n")
    print(f"Checked {sum(map(len, result.values()))} rendered pages. {len(found)} findings.")
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
