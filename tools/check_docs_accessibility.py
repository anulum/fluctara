# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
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

    from playwright.sync_api import Browser, Route

ROUTES = {
    "manual": ("/", "/getting-started/overview/", "/api/acquisition/", "/benchmarks/coverage/"),
    "sphinx": ("/", "/api/acquisition.html", "/userguide/cli.html"),
    "site": ("/", "/accessibility.html", "/sensory/"),
}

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


def audit(
    browser: Browser, directory: Path, routes: tuple[str, ...], axe: Path
) -> dict[str, dict[str, object]]:
    """Return axe results from the actual HTML pages and their built assets."""
    results: dict[str, dict[str, object]] = {}
    with serve(directory) as origin:

        def only_local(route: Route) -> None:
            """Keep the browser pass deterministic and on the local build."""
            if route.request.url.startswith(f"{origin}/"):
                route.continue_()
            else:
                route.abort()

        with browser.new_context(viewport={"width": 1280, "height": 900}) as context:
            context.route("**/*", only_local)
            page = context.new_page()
            for route in routes:
                target = directory / route.removeprefix("/")
                if route.endswith("/"):
                    target /= "index.html"
                if not target.is_file():
                    raise FileNotFoundError(f"Expected rendered page at {target}")
                response = page.goto(origin + route, wait_until="load")
                if response is None or not response.ok:
                    raise RuntimeError(f"Failed to open rendered page {target}")
                page.evaluate(axe.read_text(encoding="utf-8"))
                result = page.evaluate(AXE_QUERY)
                results[route] = {
                    "violations": result["violations"],
                    "incomplete": result["incomplete"],
                }
    return results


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

    failures = 0
    for surface, audited_routes in result.items():
        for route, findings in audited_routes.items():
            violations = findings["violations"]
            assert isinstance(violations, list)
            for violation in violations:
                print(f"{surface}{route}: {violation['id']} ({len(violation['nodes'])} nodes)")
            failures += len(violations)
    print(f"Checked {sum(map(len, result.values()))} rendered pages. {failures} violations.")
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
