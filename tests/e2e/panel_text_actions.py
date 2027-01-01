# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Text in the built-in dashboard and protocol atlas
"""Check literal text through the real account, template and message APIs."""

from __future__ import annotations

import json
import math
from importlib.util import find_spec
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page, WebSocket


_LABEL = """Dych <em>pomaly</em> & "ticho" · 雪 'α' &amp;"""


def notification_priority(page: Page, origin: str) -> None:
    """Read literal in-app notices and keep an unfamiliar priority on the default accent."""
    from playwright.sync_api import expect

    for priority in ("urgent", "routine"):
        response = page.request.post(
            origin + "/api/v1/notifications/send",
            data={
                "template_id": "session_complete",
                "context": {"protocol": f"{priority} {_LABEL}", "duration_min": 8},
                "priority": priority,
                "channels": ["in_app"],
            },
        )
        assert response.ok
    page.get_by_role("button", name="Alerts", exact=True).click()
    notices = page.locator("#notif-list .card")
    expect(notices).to_have_count(2)
    expect(notices.filter(has_text=f"urgent {_LABEL}")).to_have_css(
        "border-left-color", "rgb(239, 68, 68)"
    )
    expect(notices.filter(has_text=f"routine {_LABEL}")).to_have_css(
        "border-left-color", "rgb(6, 182, 212)"
    )
    expect(notices.locator("em")).to_have_count(0)


def coach_conversation(page: Page) -> None:
    """Each of two turns keeps the full input beside the matching answer."""
    from playwright.sync_api import expect

    page.locator('[data-panel="advancedai"]').click()
    expect(page.locator("#aa-style option").first).to_be_attached()
    page.locator("#aa-goals").fill(_LABEL)
    with page.expect_response("**/api/v1/advancedai/recommend") as recommendation:
        page.locator('#panel-advancedai [data-action="getRecommendation"]').click()
    assert recommendation.value.ok
    suggestion = recommendation.value.json()
    assert suggestion["recommended_goal"] == _LABEL
    result = page.locator("#aa-rec")
    expect(result.locator("h4")).to_have_text(_LABEL)
    expect(result.locator("p")).to_have_text(f"{_LABEL} — {suggestion['reasoning']}")
    assert result.locator("em, .badge").count() == 0

    chat = page.locator("#aa-chat")
    field = page.locator("#aa-msg")
    expected: list[str] = []
    for message in (_LABEL, f"2 < 3 & 5 > 4 · {_LABEL}"):
        field.fill(message)
        with page.expect_response("**/api/v1/advancedai/coach/chat") as receipt:
            page.locator('[data-action="sendChat"]').press("Enter")
        reply = receipt.value
        sent = reply.request.post_data_json
        assert reply.ok and isinstance(sent, dict) and sent["message"] == message
        expected.extend([f"You: {message}", f"Coach {reply.json()['message']}"])
        expect(field).to_have_value("")
        assert chat.locator(":scope > div").all_text_contents() == expected
        assert chat.locator("em").count() == 0


def scripted_conversation(page: Page) -> None:
    """A scripted conversation displays the literal input once and the matching reply."""
    from playwright.sync_api import expect

    page.locator('[data-panel="therapy"]').click()
    panel = page.locator("#panel-therapy")
    expect(panel.locator("#th-framework option").first).to_be_attached()
    with page.expect_response("**/api/v1/therapy/session/start") as start:
        panel.locator('[data-action="startSession"]').click()
    assert start.value.ok
    session = start.value.json()["id"]
    expect(panel.locator("#th-session-id")).to_have_text(session)
    panel.locator("#th-input").fill(_LABEL)
    with page.expect_response(f"**/api/v1/therapy/session/{session}/message") as receipt:
        panel.locator('[data-action="sendMessage"]').click()
    assert receipt.value.ok
    message = receipt.value.json()["response"]["content"]
    assert message
    cards = page.locator("#th-messages .card")
    expect(cards).to_have_count(2)
    expect(cards.first).to_have_text(f"You{_LABEL}")
    expect(cards.last).to_have_text(f"Scripted reply{message}")
    assert cards.locator("em").count() == 0


def atlas_template(page: Page, origin: str) -> None:
    """The selected title and its JSON agree with the shared template, including stage text."""
    from playwright.sync_api import expect

    result = page.request.post(
        f"{origin}/api/v1/protocolgen/templates",
        data={
            "name": _LABEL,
            "description": f"Description {_LABEL}",
            "goal": f"Goal {_LABEL}",
            "stages": [{"name": f"Stage {_LABEL}", "duration": 1}],
        },
    )
    assert result.ok
    data = result.json()
    assert data["name"] == _LABEL
    page.goto(f"{origin}/static/atlas.html")
    search = page.locator("#atlas-search")
    search.fill("No template has this label")
    expect(page.locator("#atlas-graph")).to_have_text("No matching templates.")
    search.fill("dYcH")
    entry = page.get_by_role("button", name=_LABEL, exact=True)
    expect(entry).to_be_visible()
    entry.press("Enter")
    detail = page.locator("#atlas-detail")
    expect(detail.get_by_role("heading")).to_have_text(_LABEL)
    assert json.loads(detail.locator("pre").inner_text()) == data
    assert detail.locator("em").count() == 0
    search.fill("Stage Dych")
    expect(detail).to_be_empty()
    expect(entry).to_be_visible()
    search.clear()
    expect(page.locator("#atlas-graph")).to_be_empty()
    expect(detail).to_be_empty()


def study_card(page: Page, origin: str) -> None:
    """Read a real draft with literal text for each free-form study identifier."""
    from playwright.sync_api import expect

    fields = {
        "title": f"Title {_LABEL}",
        "pi_id": f"Investigator {_LABEL}",
        "institution_id": f"Institute {_LABEL}",
        "template_id": f"Template {_LABEL}",
        "target_enrollment": 17,
    }
    response = page.request.post(f"{origin}/api/v1/research/studies", data=fields)
    assert response.ok
    draft = response.json()
    assert all(draft[key] == value for key, value in fields.items())
    page.locator('[data-panel="research"]').click()
    card = page.locator("#res-studies .card")
    expect(card.get_by_role("heading")).to_have_text(f"Title {_LABEL}")
    for text in ("Investigator", "Institute", "Template"):
        expect(card).to_contain_text(f"{text} {_LABEL}")
    expect(card).to_contain_text("Target: 17")
    expect(card).to_contain_text(draft["status"])
    assert card.locator("em").count() == 0
    assert "undefined" not in card.inner_text()


def validation_draft(page: Page) -> None:
    """Use the actual list response for a two-arm draft and its status."""
    from playwright.sync_api import expect

    page.locator('[data-panel="clinicalvalidation"]').click()
    panel = page.locator("#panel-clinicalvalidation")
    methods = panel.locator("#cv-randomization option")
    expect(methods.first).to_be_attached()
    assert methods.all_text_contents() == panel.locator("#cv-methods .badge").all_text_contents()
    panel.locator("#cv-title").fill(_LABEL)
    panel.locator("#cv-endpoints").fill("Item A, Item B")
    with page.expect_response("**/api/v1/clinicalvalidation/studies/create") as created:
        panel.locator('[data-action="createStudy"]').click()
    assert created.value.ok
    record = created.value.json()
    assert record["title"] == _LABEL
    card = panel.locator("#cv-studies .card")
    expect(card.get_by_role("heading")).to_have_text(_LABEL)
    expect(card.locator(".badge")).to_have_text(record["status"])
    expect(card).to_contain_text(f"Arms: {record['arm_count']}")
    assert "undefined" not in card.inner_text()
    assert card.locator("em").count() == 0


def agreement_card(page: Page) -> None:
    """Both parties and the study label survive a server round trip and a list refresh."""
    from playwright.sync_api import expect

    page.locator('[data-panel="researchcollab"]').click()
    panel = page.locator("#panel-researchcollab")
    expect(panel.locator("#rc-dsas")).to_have_text("No data sharing agreements")
    panel.locator("#rc-study").fill(f"Study {_LABEL}")
    panel.locator("#rc-provider").fill(f"From {_LABEL}")
    panel.locator("#rc-recipient").fill(f"To {_LABEL}")
    with page.expect_response("**/api/v1/researchcollab/dsa") as created:
        panel.locator('[data-action="createDSA"]').press("Enter")
    assert created.value.ok and created.value.request.method == "POST"
    data = created.value.json()
    assert data["parties"] == [f"From {_LABEL}", f"To {_LABEL}"]
    card = panel.locator("#rc-dsas .card")
    expect(card.get_by_role("heading")).to_have_text(f"From {_LABEL}")
    expect(card).to_contain_text(f"Study {_LABEL}")
    expect(card).to_contain_text(", ".join(data["parties"]))
    assert card.locator("em").count() == 0


def xr_session(page: Page) -> None:
    """Show the real environment names and distinguish the selection from saved state."""
    from playwright.sync_api import expect

    with page.expect_response("**/api/v1/webxr/environments") as listing:
        page.locator('[data-panel="webxr"]').click()
    assert listing.value.ok
    environments = listing.value.json()["environments"]
    panel = page.locator("#panel-webxr")
    expect(panel.locator("#xr-environments h4")).to_have_text([e["name"] for e in environments])
    assert "undefined" not in panel.inner_text()
    panel.locator("#xr-type").select_option("inline")
    panel.locator("#xr-viz").select_option("geometry")
    with page.expect_response("**/api/v1/webxr/sessions") as created:
        panel.locator('[data-action="createSession"]').click()
    assert created.value.ok and created.value.request.post_data_json == {"session_type": "inline"}
    data = created.value.json()
    card = panel.locator("#xr-session")
    expect(card).to_contain_text(data["session_id"])
    expect(card).to_contain_text(data["session_type"])
    expect(card.locator(".badge")).to_have_text(data["status"])
    expect(card).to_contain_text("Local selection: Geometry")
    assert "undefined" not in card.inner_text()


def certification_reference(page: Page, origin: str) -> None:
    """Show the service's actual status and sources, with no invented cost or approval."""
    from playwright.sync_api import expect

    root = f"{origin}/api/v1/clinicalcert"
    trial = {
        "template": f"Template {_LABEL}",
        "sponsor": f"Sponsor {_LABEL}",
        "principal_investigator": f"Investigator {_LABEL}",
        "sites": [f"Site {_LABEL}"],
    }
    created = page.request.post(root + "/trials", data=trial)
    assert created.ok
    with page.expect_response(root + "/roadmap") as roadmap:
        page.locator('[data-panel="clinicalcert"]').click()
    assert roadmap.value.ok
    record = roadmap.value.json()
    route = page.locator("#cc-roadmap")
    expect(route).to_contain_text(record["regulatory_status"])
    steps = record["phases"]
    expect(route.locator(".card h4")).to_have_text([step["name"] for step in steps])
    expect(route.locator("li")).to_have_text([a for step in steps for a in step["activities"]])
    for step in steps:
        for source in step["sources"]:
            expect(route).to_contain_text(source)
    assert "undefined" not in route.inner_text() and "$0" not in route.inner_text()

    with page.expect_response(root + "/regulatory/510k/checklist") as checklist:
        page.locator('[data-action="load510k"]').click()
    assert checklist.value.ok
    content = checklist.value.json()["checklist"]
    expect(page.locator("#cc-510k li")).to_have_text([row["item"] for row in content])
    assert "Optional" not in page.locator("#cc-510k").inner_text()

    with page.expect_response(root + "/regulatory/ce/requirements") as reference:
        page.locator('[data-action="loadCE"]').click()
    assert reference.value.ok
    for row in reference.value.json()["requirements"]:
        expect(page.locator("#cc-ce")).to_contain_text(row["requirement"])
        expect(page.locator("#cc-ce")).to_contain_text(row["source"])

    page.locator('[data-action="loadTrials"]').click()
    card = page.locator("#cc-trials .card")
    for prefix in ("Template", "Sponsor", "Investigator", "Site"):
        expect(card).to_contain_text(f"{prefix} {_LABEL}")
    assert card.locator("em").count() == 0
    page.locator('[data-action="loadInsurance"]').click()
    expect(page.locator("#cc-insurance")).to_have_text("No billing codes")


def phase_ring(page: Page) -> None:
    """Check the explicit unavailable message or compare two real oscillator frames."""
    from playwright.sync_api import expect

    with page.expect_websocket(lambda ws: ws.url.endswith("/ws/scpn")) as stream:
        page.locator('[data-panel="scpn"]').click()
    panel = page.locator("#panel-scpn")
    gauge = panel.locator("#scpn-r-gauge")
    expect(gauge.locator(".gauge-label")).to_have_text("R Global")
    expect(gauge.locator("svg circle")).to_have_count(2)
    step = panel.locator('[data-action="step"]')
    expect(step).to_be_disabled()
    with stream.value.expect_event("framereceived") as ready:
        panel.locator('[data-action="init"]').click()
    response = json.loads(ready.value)
    ring = panel.locator("#scpn-phase-ring")
    if find_spec("fluctara_engine") is None:
        assert response == {
            "type": "error",
            "code": "scpn_engine_unavailable",
            "msg": "The SCPN engine is unavailable right now. Please try again later.",
        }
        expect(panel.get_by_role("status")).to_have_text(response["msg"])
        expect(panel.locator('[data-action="init"]')).to_be_disabled()
        expect(step).to_be_disabled()
        expect(gauge.locator("svg")).to_be_hidden()
        expect(ring).to_be_empty()
        return

    assert response == {"type": "initialized"}
    selected = ring.get_by_role("radio", checked=True)
    for steps in ("2", "3"):
        panel.locator("#scpn-nsteps").fill(steps)
        with stream.value.expect_event(
            "framereceived", predicate=lambda data: json.loads(data)["type"] == "upde_snapshot"
        ) as snapshot:
            step.click()
        data = json.loads(snapshot.value)["data"]
        expect(panel.locator("#scpn-step-count")).to_have_text(str(data["step_count"]))
        size = len(data["theta"])
        assert size > 0
        expect(ring.locator(".phase-label")).to_have_text([f"L{i + 1}" for i in range(size)])
        circles = ring.locator(".phase-disk")
        expect(circles).to_have_count(size)
        assert circles.evaluate_all("""nodes => nodes.every(n => n instanceof SVGCircleElement
            && n.r.baseVal.value >= 8 && n.r.baseVal.value <= 14
            && n.getBoundingClientRect().width > 0)""")
        layers = ring.get_by_role("radio")
        expect(layers).to_have_count(size)
        if steps == "2":
            layers.first.press("ArrowLeft")
            expect(layers.last).to_be_checked()
            layers.last.press("Home")
            layers.first.press("ArrowRight")
            expect(layers.nth(1)).to_be_focused()
        else:
            # Updating the selected layer must not steal focus from Step.
            expect(step).to_be_focused()
        expect(layers.nth(1)).to_be_checked()
        angle = data["theta"][1] % math.tau
        shown = float((ring.locator(".phase-degrees").text_content() or "").removesuffix("°"))
        assert abs(shown - math.degrees(angle)) <= 0.051
        rad = ring.locator(".phase-radians").text_content() or ""
        shown_rad = float(rad.removesuffix(" rad"))
        assert abs(shown_rad - angle) <= 0.000051
        needle = selected.locator("line")
        x = float(needle.get_attribute("x2") or "nan")
        y = float(needle.get_attribute("y2") or "nan")
        assert abs(math.remainder(math.atan2(-y, x) - angle, math.tau)) < 0.002
        measured = float(gauge.locator(".gauge-text").text_content() or "")
        assert abs(measured - data["r_global"]) <= 0.00051
        assert gauge.locator(".gauge-fill").evaluate(
            """(n, value) => {
                const arc = parseFloat(n.getAttribute('stroke-dasharray'));
                return Math.abs(parseFloat(n.style.strokeDashoffset) / arc - (1 - value)) < 1e-5;
            }""",
            data["r_global"],
        )

    ring.get_by_role("radio").nth(3).click()
    expect(ring.locator(".phase-layer")).to_have_text("LAYER 4")
    panel.locator('[data-action="reset"]').click()
    expect(step).to_be_disabled()
    expect(gauge.locator("svg")).to_be_hidden()
    expect(ring.locator("circle, text")).to_have_count(0)
    expect(panel.locator("#scpn-step-count")).to_have_text("--")


def phase_membership_message(page: Page) -> None:
    """An ordinary account sees the live service's explanation with an empty chart."""
    from playwright.sync_api import expect

    messages: list[str] = []

    def observe(socket: WebSocket) -> None:
        """Read the membership frame before the socket closes."""
        if socket.url.endswith("/ws/scpn"):
            socket.on("framereceived", lambda frame: messages.append(json.loads(frame)["msg"]))

    page.on("websocket", observe)
    page.locator('[data-panel="scpn"]').click()
    panel = page.locator("#panel-scpn")
    status = panel.get_by_role("status")
    expect(status).to_contain_text("Pro plan")
    assert messages == [status.inner_text()]
    expect(panel.locator('[data-action="init"]')).to_be_disabled()
    expect(panel.locator('[data-action="step"]')).to_be_disabled()
    expect(panel.locator("#scpn-r-gauge svg")).to_be_hidden()


def analytics_labels(page: Page, origin: str) -> None:
    """Report the direction, sample count and full title of a saved goal."""
    from playwright.sync_api import expect

    base = f"{origin}/api/v1/analytics"
    goal = page.request.post(base + "/goals", data={"goal_type": _LABEL, "target_value": 4})
    assert goal.ok and goal.json()["goal_type"] == _LABEL
    page.locator('[data-panel="analytics"]').click()
    panel = page.locator("#panel-analytics")
    panel.locator('[data-action="loadGoals"]').click()
    saved = panel.locator("#ana-goals .card").filter(has_text=_LABEL)
    expect(saved.locator("h4")).to_have_text(_LABEL)
    expect(saved.locator(".badge")).to_have_text("0/4")
    assert saved.locator("em").count() == 0

    trends = panel.locator("#ana-trends")
    for duration in (20, 70):
        record = page.request.post(base + "/sessions/record", data={"duration_seconds": duration})
        assert record.ok
        with page.expect_response(base + "/trends/*") as result:
            panel.locator('[data-action="loadTrends"]').click()
        assert result.value.ok
        data = result.value.json()
        expect(trends).to_contain_text(data["metric"])
        expect(trends).to_contain_text(str(data["data_points"]))
        if data["data_points"] < 2:
            expect(trends).to_contain_text("Not enough data")
        else:
            expect(trends).to_contain_text(data["direction"])
        assert "undefined" not in trends.inner_text() and "%" not in trends.inner_text()
