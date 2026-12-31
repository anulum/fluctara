# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Browser simulation controls
"""Exercise the served dashboard controls on real local session streams."""

from __future__ import annotations

import json
from importlib.util import find_spec
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route, WebSocketRoute


def orchestrator_start_and_abort(page: Page) -> None:
    """Exercise the actual account socket, synthetic session, privacy choice and abort."""
    from playwright.sync_api import expect

    server_url = str(page.evaluate("location.origin"))
    page.get_by_role("button", name="Session", exact=True).click()
    state = page.locator("#orch-state")
    start = page.get_by_role("button", name="Start Session", exact=True)
    abort = page.get_by_role("button", name="Abort", exact=True)
    expect(state).to_have_text("IDLE", timeout=60_000)
    start.click()
    expect(page.locator("#orch-summary")).to_contain_text("Biometric consent is required")
    expect(state).to_have_text("IDLE")
    expect(abort).to_be_hidden()
    consent = page.request.post(
        server_url + "/api/v1/privacy/consent",
        data={"purpose": "PUR-BIOMETRIC", "granted": True},
    )
    assert consent.ok
    start.press("Enter")
    if find_spec("fluctara_engine") is None:
        expect(page.locator("#orch-summary")).to_have_text(
            "The session could not start right now. Please try again later.", timeout=30_000
        )
        expect(state).to_have_text("IDLE")
        expect(start).to_be_enabled()
        expect(abort).to_be_hidden()
        return
    expect(state).to_have_text("BASELINE", timeout=60_000)
    expect(start).to_be_hidden()
    abort.click()
    expect(page.locator("#orch-summary")).to_contain_text("ABORTED", timeout=60_000)
    expect(start).to_be_enabled()
    expect(abort).to_be_hidden()


def pacer_selection_and_stream(page: Page) -> None:
    """A keyboard selection starts the chosen REST session and shows its real phase events."""
    from playwright.sync_api import expect

    server_url = str(page.evaluate("location.origin"))
    panel = page.locator("#panel-breathpacer")
    page.get_by_role("button", name="Breath Pacer", exact=True).click()
    expect(panel.locator("#bp-status")).to_have_text("Available")
    start = panel.get_by_role("button", name="Start", exact=True)
    expect(start).to_be_disabled()
    choice = panel.locator('#bp-patterns button[value="box"]')
    choice.press("Enter")
    expect(choice).to_have_attribute("aria-pressed", "true")
    expect(panel.locator("#bp-selected")).to_have_text("box")
    panel.get_by_role("button", name="Recommend", exact=True).click()
    expect(panel.locator("#bp-recommend")).to_contain_text("focus")
    with page.expect_response("**/api/v2/breath-pacer/session/start") as opened:
        start.click()
    assert opened.value.ok
    data = opened.value.json()
    assert data["pattern"]["id"] == "box"
    assert data["duration_seconds"] == 300
    session = data["session_id"]
    expect(panel.locator("#bp-session-id")).to_have_text(session)
    expect(choice).to_be_disabled()
    expect(panel.locator("#bp-phase")).not_to_have_text("idle", timeout=60_000)
    expect(panel.locator("#bp-progress")).not_to_have_css("width", "0px")
    page.get_by_role("button", name="Dashboard", exact=True).click()
    page.get_by_role("button", name="Breath Pacer", exact=True).click()
    with page.expect_response(f"**/api/v2/breath-pacer/session/{session}/stop") as closed:
        panel.get_by_role("button", name="Stop", exact=True).click()
    assert closed.value.ok
    expect(panel.locator("#bp-phase")).to_have_text("idle")
    expect(start).to_be_enabled()
    saved = page.request.get(server_url + "/api/v2/breath-pacer/session/" + session)
    assert saved.ok and saved.json()["is_active"] is False


def blueprint_controls(page: Page) -> None:
    """Keep original blueprint objects across sorting, reloading and repeated selections."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Protocol Gen", exact=True).click()
    button = page.get_by_role("button", name="Generate blueprint", exact=True)
    expect(button).to_be_disabled()
    choices = page.locator("#pg-goals")
    output = page.locator("#pg-blueprint")
    choices.get_by_role("button", name="focus", exact=True).press("Enter")
    duration = page.get_by_label("Duration", exact=True)
    duration.fill("0")
    button.click()
    assert not duration.evaluate("field => field.validity.valid")
    expect(page.locator("#pg-list").get_by_role("button")).to_have_count(0)
    for goal, seconds in (("focus", 600), ("sleep", 900)):
        choices.get_by_role("button", name=goal, exact=True).press("Enter")
        page.get_by_label("Duration", exact=True).fill(str(seconds))
        with page.expect_response(
            lambda response: (
                response.url.endswith("/protocolgen/blueprints")
                and response.request.method == "POST"
            )
        ) as created:
            button.click()
        assert created.value.ok
        expect(output).to_contain_text(goal)
        expect(output).to_contain_text(f"{seconds}s")
        expect(button).to_be_enabled()
    saved = page.locator("#pg-list").get_by_role("button")
    expect(saved).to_have_count(2)
    saved.filter(has_text="focus").press("Space")
    expect(output).to_contain_text("focus")
    expect(output).to_contain_text("600s")
    saved.filter(has_text="sleep").click()
    expect(output).to_contain_text("sleep")


def entrainment_transport(page: Page) -> None:
    """Exercise a generated protocol card, a fresh socket and one full set of state changes."""
    from playwright.sync_api import expect

    with (
        page.expect_websocket(lambda ws: ws.url.endswith("/ws/entrainment")) as opened,
        page.expect_response("**/entrainment/protocols") as catalogue,
    ):
        page.get_by_role("button", name="Entrainment", exact=True).click()
    panel = page.locator("#panel-entrainment")
    grid = panel.locator("#ent-protocol-grid")
    start = panel.get_by_role("button", name="Start", exact=True)
    if find_spec("fluctara_engine") is None:
        assert catalogue.value.status == 503
        assert catalogue.value.json()["detail"] == "Rust engine not available"
        expect(grid).to_have_text("The native protocol engine is unavailable.")
        expect(grid.get_by_role("button")).to_have_count(0)
        expect(start).to_be_disabled()
        return
    assert catalogue.value.ok and catalogue.value.json()["protocols"]
    first = grid.get_by_role("button").first
    first.press("Enter")
    expect(first).to_have_attribute("aria-pressed", "true")
    state = panel.locator("#ent-state-badge")
    with opened.value.expect_event(
        "framereceived",
        predicate=lambda data: json.loads(data)["type"] == "phase_update",
        timeout=30_000,
    ) as updated:
        start.click()
    assert json.loads(updated.value)["progress"] > 0
    expect(state).to_have_text("running")
    expect(panel.locator("#ent-progress-text")).not_to_have_text("0%")
    panel.get_by_role("button", name="Pause", exact=True).click()
    expect(state).to_have_text("paused")
    expect(first).to_be_disabled()
    with opened.value.expect_event(
        "framereceived", predicate=lambda data: json.loads(data)["type"] == "phase_update"
    ) as resumed:
        panel.get_by_role("button", name="Resume", exact=True).click()
    assert json.loads(resumed.value)["progress"] > json.loads(updated.value)["progress"]
    expect(state).to_have_text("running")
    panel.get_by_role("button", name="Stop", exact=True).press("Space")
    expect(first).to_be_enabled()
    expect(panel.locator("#ent-progress-text")).to_have_text("0%")
    expect(state).to_have_text("idle")
    expect(start).to_be_enabled()


def expansion_selection(page: Page) -> None:
    """Keep two synthetic score series in the selected record and reject invalid input."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Clinical Expansion", exact=True).click()
    panel = page.locator("#panel-expansion")
    first = panel.locator("#exp-protocols").get_by_role("button").first
    start = panel.get_by_role("button", name="Start Session", exact=True)
    stop = panel.get_by_role("button", name="Stop", exact=True)
    expect(start).to_be_disabled()
    first.press("Enter")
    expect(first).to_have_attribute("aria-pressed", "true")
    expect(panel.locator("#exp-params")).to_contain_text("Duration")
    with page.expect_response("**/expansion/sessions/start") as opened:
        start.click()
    assert opened.value.ok
    data = opened.value.json()
    assert data["protocol"] == first.get_attribute("value")
    session = data["session_id"]
    expect(first).to_be_disabled()
    expect(start).to_be_disabled()
    pain = panel.get_by_label("Pain (0-10)")
    record = panel.get_by_role("button", name="Record pain")
    pain.fill("11")
    record.click()
    scores = panel.locator("#exp-scores")
    expect(scores).to_be_empty()
    for value in ("0", "4"):
        pain.fill(value)
        with page.expect_response(f"**/expansion/sessions/{session}/pain") as saved:
            record.press("Enter")
        assert saved.value.ok
        expect(pain).to_have_value("")
    expect(scores).to_contain_text("Pain: 0, 4")
    panel.get_by_label("Anxiety (0-10)").fill("2")
    panel.get_by_role("button", name="Record anxiety").click()
    expect(scores).to_contain_text("Anxiety: 2")
    expect(scores).to_contain_text("Pain: 0, 4")
    with page.expect_response(f"**/expansion/sessions/{session}/stop*") as closed:
        stop.click()
    assert closed.value.ok
    expect(stop).to_be_disabled()
    expect(start).to_be_enabled()
    expect(record).to_be_disabled()


def orchestrator_withdrawal(page: Page) -> None:
    """Revoking a real choice while streaming must stop samples and return to a usable state."""
    from playwright.sync_api import expect

    consent = str(page.evaluate("location.origin")) + "/api/v1/privacy/consent"
    assert page.request.post(consent, data={"purpose": "PUR-BIOMETRIC", "granted": True}).ok
    with page.expect_websocket(lambda ws: ws.url.endswith("/ws/orchestrator")) as opened:
        page.get_by_role("button", name="Session", exact=True).click()
    connection = opened.value
    panel = page.locator("#panel-orchestrator")
    start = panel.get_by_role("button", name="Start Session")
    expect(start).to_be_enabled(timeout=60_000)
    if find_spec("fluctara_engine") is None:
        # With no native safety services, the withdrawal precedes any recording.
        assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC").ok
        with page.expect_response("**/privacy/processing/check") as choice:
            start.click()
        assert choice.value.ok and choice.value.json()["allowed"] is False
        expect(panel.locator("#orch-summary")).to_contain_text("Biometric consent is required")
        expect(start).to_be_enabled()
        expect(panel.locator("#orch-state")).to_have_text("IDLE")
        return
    with connection.expect_event(
        "framereceived", predicate=lambda value: json.loads(value)["type"] == "tick_result"
    ) as first:
        start.click()
    assert json.loads(first.value)["state"] == "baseline"
    with connection.expect_event(
        "framereceived",
        predicate=lambda value: json.loads(value).get("code") == "privacy_choice_required",
    ) as denied:
        assert page.request.post(consent + "/withdraw/PUR-BIOMETRIC").ok
    assert json.loads(denied.value)["purpose"] == "PUR-BIOMETRIC"
    expect(panel.locator("#orch-summary")).to_contain_text("stopped sending samples")
    expect(start).to_be_enabled(timeout=60_000)
    expect(panel.locator("#orch-state")).to_have_text("IDLE")
    expect(panel.get_by_role("button", name="Abort")).to_be_hidden()


def pacer_offline_recovery(page: Page) -> None:
    """Recover an interrupted catalogue load and retain Stop after a failed request."""
    from playwright.sync_api import expect

    tab = page.get_by_role("button", name="Breath Pacer", exact=True)
    panel = page.locator("#panel-breathpacer")
    page.route("**/breath-pacer/patterns", lambda route: route.abort(), times=1)
    page.route("**/breath-pacer/status", lambda route: route.abort(), times=1)
    tab.click()
    expect(panel.locator("#bp-status")).to_have_text("Unavailable")
    expect(panel.locator("#bp-patterns")).to_have_text("Could not load patterns.")
    start = panel.get_by_role("button", name="Start", exact=True)
    expect(start).to_be_disabled()
    tab.click()
    expect(panel.locator("#bp-status")).to_have_text("Available")
    panel.locator('#bp-patterns button[value="box"]').click()
    with page.expect_response("**/breath-pacer/session/start") as opened:
        start.click()
    assert opened.value.ok
    session = opened.value.json()["session_id"]
    stop = panel.get_by_role("button", name="Stop", exact=True)
    endpoint = f"**/breath-pacer/session/{session}/stop"
    page.route(endpoint, lambda route: route.abort(), times=1)
    with page.expect_event(
        "requestfailed", predicate=lambda req: req.url.endswith(f"/{session}/stop")
    ):
        stop.click()
    expect(stop).to_be_enabled()
    expect(panel.locator("#bp-session-id")).to_have_text(session)
    with page.expect_response(endpoint) as closed:
        stop.click()
    assert closed.value.ok
    expect(panel.locator("#bp-phase")).to_have_text("idle")
    expect(start).to_be_enabled()


def geometry_session(page: Page) -> None:
    """Test all four commands on the isolated, entitled simulation socket."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="SSGF Geometry", exact=True).click()
    panel = page.locator("#panel-ssgf")
    status = panel.locator("#ssgf-status")
    expect(status).to_contain_text("Connected.", timeout=30_000)
    init = panel.get_by_role("button", name="Init", exact=True)
    step = panel.get_by_role("button", name="Step", exact=True)
    audio = panel.get_by_role("button", name="Audio Map", exact=True)
    expect(step).to_be_disabled()
    init.press("Enter")
    if find_spec("fluctara_engine") is None:
        expect(status).to_have_text("SSGF compiled engine is unavailable.", timeout=30_000)
        expect(step).to_be_disabled()
        expect(audio).to_be_disabled()
    else:
        expect(status).to_contain_text("Initialised.", timeout=30_000)
        panel.get_by_label("Outer Steps").fill("1")
        step.click()
        expect(status).to_contain_text("199 steps remaining", timeout=30_000)
        audio.press("Space")
        expect(status).to_have_text("Current simulation audio intent displayed.")
        assert len(json.loads(panel.locator("#ssgf-audio-map").inner_text())) == 17
    panel.get_by_role("button", name="Reset", exact=True).click()
    expect(status).to_contain_text("Reset.")
    expect(panel.locator("#ssgf-audio-map")).to_have_text("--")
    expect(init).to_be_enabled()
    expect(step).to_be_disabled()
    expect(audio).to_be_disabled()


def session_navigation(page: Page) -> None:
    """A late grant check or a network failure must not start a session after navigation."""
    from playwright.sync_api import expect

    pending: list[Route] = []
    consent = str(page.evaluate("location.origin")) + "/api/v1/privacy/consent"
    assert page.request.post(consent, data={"purpose": "PUR-BIOMETRIC", "granted": True}).ok
    dashboard = page.get_by_role("button", name="Dashboard", exact=True)
    tab = page.get_by_role("button", name="Session", exact=True)
    start = page.get_by_role("button", name="Start Session", exact=True)
    state = page.locator("#orch-state")
    summary = page.locator("#orch-summary")
    check = "**/privacy/processing/check"
    tab.click()
    for drop in (False, True):
        expect(start).to_be_enabled(timeout=30_000)
        page.route(check, pending.append, times=1)
        with page.expect_request(check):
            start.click()
        expect(state).to_have_text("CHECKING")
        dashboard.click()
        assert len(pending) == 1
        if drop:
            with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/check")):
                pending.pop().abort()
        else:
            with page.expect_response(check) as reply:
                pending.pop().continue_()
            assert reply.value.ok and reply.value.json()["allowed"] is True
        tab.click()
        expect(state).to_have_text("IDLE", timeout=30_000)
        expect(summary).not_to_contain_text("Simulation running")
    page.route(check, lambda route: route.abort(), times=1)
    start.click()
    expect(summary).to_contain_text("Could not check your privacy choice.")
    expect(state).to_have_text("IDLE")
    expect(start).to_be_enabled()


def pacer_external_stop(page: Page) -> None:
    """Return to a delayed start, then observe the owner's Stop from a second client."""
    from playwright.sync_api import expect

    tab = page.get_by_role("button", name="Breath Pacer", exact=True)
    tab.click()
    panel = page.locator("#panel-breathpacer")
    panel.locator('#bp-patterns button[value="box"]').click()
    start = panel.get_by_role("button", name="Start", exact=True)
    endpoint = "**/breath-pacer/session/start"
    wait: list[Route] = []
    page.route(endpoint, wait.append, times=1)
    with page.expect_request(endpoint):
        start.click()
    page.get_by_role("button", name="Dashboard", exact=True).click()
    with page.expect_response(endpoint) as admitted:
        wait.pop().continue_()
    session = admitted.value.json()["session_id"]
    expect(panel.locator("#bp-session-id")).to_have_text(session)
    with page.expect_websocket(lambda ws: ws.url.endswith("/ws/" + session)) as stream:
        tab.click()
    expect(panel.get_by_role("button", name="Stop", exact=True)).to_be_enabled()
    url = str(page.evaluate("location.origin")) + "/api/v2/breath-pacer/session/" + session
    with stream.value.expect_event(
        "framereceived", predicate=lambda data: json.loads(data)["type"] == "session_complete"
    ):
        assert page.request.post(url + "/stop").ok
    expect(panel.locator("#bp-phase")).to_have_text("idle")
    expect(panel.locator("#bp-session-id")).to_have_text("--")
    expect(start).to_be_enabled()


def interrupted_catalogue(page: Page) -> None:
    """A delayed catalogue or an offline connection cannot modify an abandoned view."""
    from playwright.sync_api import expect

    nav = page.get_by_role("button", name="Entrainment", exact=True)
    dashboard = page.get_by_role("button", name="Dashboard", exact=True)
    catalogue = "**/entrainment/protocols"
    grid = page.locator("#ent-protocol-grid")
    waits: list[Route] = []
    for drop in (False, True):
        page.route(catalogue, waits.append, times=1)
        with page.expect_request(catalogue):
            nav.click()
        dashboard.click()
        if drop:
            with page.expect_event(
                "requestfailed", predicate=lambda r: r.url.endswith("/protocols")
            ):
                waits.pop().abort()
        else:
            with page.expect_response(catalogue) as old:
                waits.pop().continue_()
            assert old.value.status == (503 if find_spec("fluctara_engine") is None else 200)
        expect(grid).to_be_empty()
    page.route(catalogue, lambda route: route.abort(), times=1)
    nav.click()
    expect(grid).to_have_text("Could not load protocols.")
    expect(page.get_by_role("button", name="Start", exact=True)).to_be_disabled()
    dashboard.click()


def session_reconnections(page: Page) -> None:
    """Interrupt only the transport. Both ends use the real session protocol throughout."""
    from playwright.sync_api import expect

    links: list[tuple[WebSocketRoute, WebSocketRoute]] = []

    def connect(client: WebSocketRoute) -> None:
        """Forward every message to its real destination, including reconnects."""
        links.append((client, client.connect_to_server()))

    def disconnect() -> None:
        """Close both sides of this link. No status frame is injected."""
        browser, server = links[-1]
        browser.close()
        server.close()

    page.route_web_socket("**/ws/orchestrator", connect)
    page.get_by_role("button", name="Session", exact=True).click()
    state = page.locator("#orch-state")
    expect(state).to_have_text("IDLE", timeout=30_000)
    disconnect()
    expect(state).to_have_text("DISCONNECTED")
    expect(state).to_have_text("IDLE", timeout=30_000)
    expect(page.get_by_role("button", name="Start Session", exact=True)).to_be_enabled()
    assert len(links) == 2

    page.route_web_socket("**/ws/entrainment", connect)
    page.get_by_role("button", name="Entrainment", exact=True).click()
    grid = page.locator("#ent-protocol-grid")
    badge = page.locator("#ent-state-badge")
    if find_spec("fluctara_engine") is not None:
        grid.get_by_role("button").first.click()
        page.get_by_role("button", name="Start", exact=True).click()
        expect(badge).to_have_text("running")
    else:
        expect(grid).to_have_text("The native protocol engine is unavailable.")
    disconnect()
    expect(badge).to_have_text("Disconnected")
    expect(badge).to_have_text("idle", timeout=30_000)
    expect(page.get_by_role("button", name="Stop", exact=True)).to_be_hidden()
    assert len(links) == 4
    # A status reader can still ask for the earlier session after a reconnect.
    # Query the real endpoint and let its refusal reach the dashboard unchanged.
    links[-1][1].send(json.dumps({"action": "snapshot"}))
    expect(page.locator("#panel-notices")).to_contain_text("no active session")
    expect(badge).to_have_text("idle")

    page.route_web_socket("**/breath-pacer/ws/*", connect)
    page.get_by_role("button", name="Breath Pacer", exact=True).click()
    page.locator('#bp-patterns button[value="box"]').click()
    page.get_by_role("button", name="Start", exact=True).click()
    phase = page.locator("#bp-phase")
    expect(phase).not_to_have_text("idle")
    session = page.locator("#bp-session-id").inner_text()
    disconnect()
    expect(phase).to_have_text("Reconnecting…")
    expect(phase).not_to_have_text("Reconnecting…", timeout=30_000)
    expect(page.locator("#bp-session-id")).to_have_text(session)
    assert len(links) == 6
    page.get_by_role("button", name="Stop", exact=True).click()
    expect(phase).to_have_text("idle")
