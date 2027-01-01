# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test both manuals against the mounted application
"""Exercise documented API addresses, including the routes outside OpenAPI."""

from __future__ import annotations

from pathlib import Path

import pytest
from tools.manual_routes import manual_route_findings

from fluctara.api.v1.surface_ledger import RouteOperation, router_operations
from fluctara.platform.route_warmup import materialise_included_routers
from fluctara.server import create_app


@pytest.fixture(scope="module")
def routes() -> tuple[RouteOperation, ...]:
    """Include the optional loopback metrics endpoint alongside the usual routes."""
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("FLUCTARA_METRICS_ENABLED", "1")
        app = create_app()
        materialise_included_routers(app.routes)
        return router_operations(app.router)


@pytest.mark.parametrize(("directory", "extension"), [("manual", "md"), ("sphinx", "rst")])
def test_published_routes(
    directory: str, extension: str, routes: tuple[RouteOperation, ...]
) -> None:
    """A page may describe an API family but must call a concrete operation."""
    root = Path(__file__).resolve().parents[2] / "docs" / directory
    pages = sorted(root.rglob(f"*.{extension}"))
    assert pages, f"No manual pages under {root}"
    errors = manual_route_findings(pages, routes)
    assert not errors, "\n".join(errors)


@pytest.mark.parametrize("quote", ["`", "``"])
def test_invented_routes_and_wrong_methods(
    tmp_path: Path, routes: tuple[RouteOperation, ...], quote: str
) -> None:
    """Check both markups for the original error and plausible stale alternatives."""
    page = tmp_path / ("guide.md" if quote == "`" else "guide.rst")
    page.write_text(
        f"**Prefix:** {quote}/api/v1/evs{quote}\n\n"
        f"Send {quote}PUT /api/v1/evs/config{quote}.\n"
        f"{quote}POST /api/v1/evs/session/summary{quote}\n"
        f"{quote}GET /api/v1/evs{quote}\n"
        f"{quote}GET /static/made-up{quote}\n"
        "wss://localhost:8000/ws/invented\n"
        "client.get('/api/v1/evs/reset')\n"
        "curl -X POST https://api.fluctara.com/api/v1/made-up\n"
        f"{quote}GET /ws/evs{quote}\n"
        f"See {quote}/api/v1/evs/unregistered{quote}.\n"
        "The former GET /api/v1/evs/history was removed.\n"
        "GET and POST /api/v1/evs/reset\n"
        "curl --request PUT -H 'Accept: application/json' http://localhost/api/v1/evs/target\n"
        "GET /api/v1/visual/previews/sample.png\n"
        "GET /api/v1/protocols/session/example/extra\n",
        encoding="utf-8",
    )
    assert manual_route_findings([page], routes) == [
        f"{page}:3: PUT /api/v1/evs/config (no matching route)",
        f"{page}:4: POST /api/v1/evs/session/summary (no matching route)",
        f"{page}:5: GET /api/v1/evs (no matching route)",
        f"{page}:6: GET /static/made-up (no matching route)",
        f"{page}:7: WS /ws/invented (no matching route)",
        f"{page}:8: GET /api/v1/evs/reset (no matching route)",
        f"{page}:9: POST /api/v1/made-up (no matching route)",
        f"{page}:10: GET /ws/evs (no matching route)",
        f"{page}:11: /api/v1/evs/unregistered (no matching route)",
        f"{page}:12: GET /api/v1/evs/history (still registered)",
        f"{page}:13: GET /api/v1/evs/reset (no matching route)",
        f"{page}:14: PUT /api/v1/evs/target (no matching route)",
        f"{page}:15: GET /api/v1/visual/previews/sample.png (no matching route)",
        f"{page}:16: GET /api/v1/protocols/session/example/extra (no matching route)",
    ]


def test_relative_routes_use_the_version_in_the_table(
    tmp_path: Path, routes: tuple[RouteOperation, ...]
) -> None:
    """A link to a second version cannot lend that version's routes to the table."""
    markdown = tmp_path / "api.md"
    markdown.write_text(
        "**Prefix:** `/api/v1/therapy`\n\n"
        "| POST | `/analyze/text` | See `/api/v3/therapy/status` |\n"
        "| POST | `/analyze/biometric-fusion` | |\n\n"
        "Send `POST /analyze/biometric-fusion`.\n"
        "| `/missing-short` | Unknown operation |\n"
        "See the endpoint `/also-absent`.\n"
        "Register the exact HTTPS POST path `/status`.\n",
        encoding="utf-8",
    )
    sphinx = tmp_path / "api.rst"
    sphinx.write_text(
        "**Prefix:** ``/api/v1/evs``\n\n"
        "   * - GET\n"
        "     - ``/session/summary``\n"
        "   * - GET\n"
        "     - ``/session-summary``\n"
        "   * - ``/missing-cell``\n",
        encoding="utf-8",
    )
    assert manual_route_findings([markdown, sphinx], routes) == [
        f"{markdown}:4: POST /analyze/biometric-fusion (no matching route)",
        f"{markdown}:6: POST /analyze/biometric-fusion (no matching route)",
        f"{markdown}:7: /missing-short (no matching route)",
        f"{markdown}:8: /also-absent (no matching route)",
        f"{markdown}:9: POST /status (no matching route)",
        f"{sphinx}:6: GET /session-summary (no matching route)",
        f"{sphinx}:7: /missing-cell (no matching route)",
    ]


def test_examples_and_external_links(tmp_path: Path, routes: tuple[RouteOperation, ...]) -> None:
    """Accept real paths with parameters, queries, alternative names and local URLs."""
    page = tmp_path / "calls.md"
    page.write_text(
        "GET /api/v1/protocols/session/demo-id?verbose=1\n"
        "GET /api/v1/protocols/session/{id}\n"
        "POST /api/v1/protocols/{gamma,vagus}/generate\n"
        "curl http://127.0.0.1:8000/metrics\n"
        "curl -d '{}' http://localhost/api/v1/evs/reset\n"
        "wss://api.fluctara.com/ws/evs\n"
        "GET https://example.org/api/v1/this-is-external\n"
        "GET /api/v1/visual/previews/example.svg\n"
        "HEAD and POST to `/api/v1/health-data/withings/webhook`\n"
        "GET /api/v1/evs/session/summary\n"
        "The former GET /api/v1/evs/session-summary was removed.\n",
        encoding="utf-8",
    )
    assert manual_route_findings([page], routes) == []
