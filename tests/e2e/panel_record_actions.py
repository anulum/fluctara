# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account browser scenarios
"""Exercise generated controls against records owned by isolated local users."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route


def channel_records_and_message_text(page: Page) -> None:
    """Two channels keep their identifiers, messages and listener counts after refresh."""
    from playwright.sync_api import expect

    panel = page.locator("#panel-realtime")
    page.get_by_role("button", name="Messaging", exact=True).click()
    inputs = panel.get_by_label("Channel name")
    panel.get_by_role("button", name="Create").click()
    notices = page.locator("#panel-notices")
    expect(notices).to_contain_text("Channel name required")
    send = panel.get_by_role("button", name="Send")
    send.click()
    expect(notices).to_contain_text("Select a channel first")
    names = ("O'Brien & <em>Studio</em>", 'Audio "two"')
    for name in names:
        inputs.fill(name)
        with page.expect_response(
            lambda response: (
                response.url.endswith("/collab/channels") and response.request.method == "POST"
            )
        ) as created:
            panel.get_by_role("button", name="Create").click()
        assert created.value.ok
        expect(panel.get_by_role("button").filter(has_text=name)).to_have_count(1)
    first = panel.get_by_role("button").filter(has_text=names[0])
    expect(first.locator("em")).to_have_count(0)
    first.locator(".choice-title").click()
    messages = panel.locator("#rt-messages")
    expect(messages).to_have_text("No messages")
    send.click()
    expect(notices).to_contain_text("Message required")
    text = "It's ready <strong>today</strong>"
    panel.get_by_label("Channel message").fill(text)
    # Two activations in one turn, before the first request can return.
    send.evaluate("button => { button.click(); button.click(); }")
    expect(messages).to_contain_text(text)
    expect(send).not_to_have_attribute("aria-busy", "true")
    expect(messages.locator(".action-row")).to_have_count(1)
    expect(messages.locator("strong")).to_have_count(0)
    panel.get_by_role("button").filter(has_text=names[1]).press("Space")
    expect(messages).to_have_text("No messages")
    first.click()
    expect(messages).to_contain_text(text)
    expect(messages.locator(".action-row")).to_have_count(1)
    second = panel.get_by_role("button").filter(has_text=names[1])
    page.route("**/collab/channels/*/messages", lambda route: route.abort(), times=1)
    second.click()
    expect(messages).to_have_text("Could not load messages.")
    first.click()
    expect(messages).to_contain_text(text)
    waiting: list[Route] = []
    reads = "**/collab/channels/*/messages"
    for drop in (False, True):
        page.route(reads, waiting.append, times=1)
        with page.expect_request(reads):
            second.click()
        expect(messages).to_have_text("Loading messages…")
        first.click()
        expect(messages).to_contain_text(text)
        if drop:
            waiting.pop().abort()
        else:
            with page.expect_response(reads) as reply:
                waiting.pop().continue_()
            assert reply.value.ok and reply.value.json()["messages"] == []
        expect(second).not_to_have_attribute("aria-busy", "true")
        expect(messages).to_contain_text(text)
    draft = panel.get_by_label("Channel message")
    for switch in (False, True):
        page.route("**/collab/messages", waiting.append, times=1)
        draft.fill("Sent to the first channel")
        with page.expect_request("**/collab/messages"):
            send.press("Enter")
        if switch:
            second.click()
            expect(messages).to_have_text("No messages")
        draft.fill("Draft for the next message")
        with page.expect_response("**/collab/messages") as delivered:
            waiting.pop().continue_()
        assert delivered.value.ok
        expect(send).not_to_have_attribute("aria-busy", "true")
        expect(draft).to_have_value("Draft for the next message")
        if switch:
            expect(messages).to_have_text("No messages")
            first.click()
        expect(messages).to_contain_text("Sent to the first channel")


def session_record_buttons(page: Page) -> None:
    """Cancel one deletion, delete only the selected record and export a real outcome."""
    from playwright.sync_api import expect

    server_url = str(page.evaluate("location.origin"))
    base = server_url + "/api/v1"
    sessions = []
    for protocol in ("first", "second"):
        created = page.request.post(base + "/sessions", data={"protocol_id": protocol})
        assert created.ok
        sessions.append(created.json()["id"])
    assert page.request.post(
        base + "/privacy/consent", data={"purpose": "PUR-BIOMETRIC", "granted": True}
    ).ok
    for grade in ("A", "C", "F"):
        entry = page.request.post(base + "/sessions", data={})
        assert entry.ok
        url = base + "/sessions/" + entry.json()["id"]
        scored = page.request.patch(url, data={"evs_grade": grade, "duration_s": 19.0})
        assert scored.ok and scored.json()["evs_grade"] == grade
    page.get_by_role("button", name="Sessions", exact=True).click()
    table = page.locator("#sessions-list")
    for grade, colour in (("A", "green"), ("C", "amber"), ("F", "red")):
        badge = table.locator(".badge-" + colour)
        expect(badge).to_have_text(grade)
        row = table.get_by_role("row").filter(has=page.locator(".badge-" + colour))
        expect(row.locator("td").nth(1)).to_have_text("--")
    remove = page.get_by_role("button", name=f"Delete session {sessions[1]}")
    page.once("dialog", lambda dialog: dialog.dismiss())
    remove.click()
    assert page.request.get(base + "/sessions/" + sessions[1]).ok
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(f"**/api/v1/sessions/{sessions[1]}") as deleted:
        remove.click()
    assert deleted.value.ok
    expect(remove).to_have_count(0)
    expect(page.get_by_role("button", name=f"Delete session {sessions[0]}")).to_be_visible()
    assert page.request.get(base + "/sessions/" + sessions[0]).ok
    page.get_by_role("button", name="Outcomes", exact=True).click()
    compliance = page.locator("#clin-compliance")
    expect(compliance).to_contain_text("No grades")
    outcome = page.request.post(
        base + "/clinical/record", data={"protocol_id": "first", "duration_s": 60}
    )
    assert outcome.ok
    session = outcome.json()["session_id"]
    legacy = page.request.post(
        base + "/clinical/record", data={"protocol_id": "", "duration_s": 15, "evs_grade": ""}
    )
    assert legacy.ok
    page.get_by_role("button", name="Outcomes", exact=True).click()
    legacy_id = legacy.json()["session_id"]
    missing = page.get_by_role("button", name=f"Export FHIR for session {legacy_id}")
    row = page.locator("#clin-outcomes tr").filter(has=missing)
    expect(row.locator("td").nth(1)).to_have_text("--")
    expect(row.locator(".badge")).to_have_text("F")
    expect(compliance).to_contain_text("F · 2")
    with page.expect_download() as exported:
        page.get_by_role("button", name=f"Export FHIR for session {session}").press("Enter")
    download = exported.value
    assert download.suggested_filename == f"fhir_{session}.json"
    assert json.loads(download.path().read_bytes())["resourceType"] == "Observation"


def mobile_and_optical_records(page: Page) -> None:
    """Visit the real registry and verify record selection with physical hardware disabled."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Mobile", exact=True).click()
    mobile = page.locator("#panel-mobile")
    mobile.get_by_label("Platform").select_option("web")
    with page.expect_response("**/mobile/device/register") as created:
        mobile.get_by_role("button", name="Register").click()
    assert created.value.ok
    registered = created.value.json()["device_id"]
    with page.expect_response(f"**/mobile/sync/status/{registered}") as lookup:
        mobile.get_by_role("button").filter(has_text=registered).press("Enter")
    assert lookup.value.ok
    expect(mobile.locator("#mob-device-id")).to_have_text(registered)
    mobile.get_by_label("Title").fill("Local device test")
    mobile.get_by_label("Body").fill("No push token is registered.")
    with page.expect_response("**/mobile/notifications/send") as message:
        mobile.get_by_role("button", name="Send", exact=True).click()
    assert message.value.ok and message.value.json()["total_sent"] == 0
    assert message.value.json()["title"] == "Local device test"
    expect(page.locator("#panel-notices")).to_contain_text("Simulated notification recorded")
    page.get_by_role("button", name="fNIRS", exact=True).click()
    optical = page.locator("#panel-fnirs")
    types = optical.get_by_label("Device type", exact=True)
    expect(types.locator("option").first).to_be_attached()
    models = types.locator("option").evaluate_all("nodes => nodes.map(o => o.value)")
    assert len(models) >= 2
    types.select_option(models[1])
    with page.expect_response("**/fnirs/device/connect") as selected:
        optical.locator('[data-action="connectDevice"]').click()
    assert selected.value.ok and selected.value.json()["device"] == models[1]
    with page.expect_response("**/fnirs/device/connect") as direct:
        optical.locator("#fn-devices").get_by_role("button", name="Connect").first.press("Enter")
    assert direct.value.ok and direct.value.json()["device"] == models[0]
    expect(types).to_have_value(models[0])
    expect(optical.get_by_label("Device record ID")).to_have_value(direct.value.json()["id"])


def community_joins(page: Page, loaded_page: Page) -> None:
    """Join as a second account, fill the last seat and keep running sessions read-only."""
    from playwright.sync_api import expect

    server_url = str(page.evaluate("location.origin"))
    base = server_url + "/api/v1/community"
    host = loaded_page.request
    nav = page.get_by_role("button", name="Social", exact=True)
    nav.click()
    panel = page.locator("#panel-community")
    expect(panel.locator("#cm-marketplace")).to_have_text("No protocols")
    expect(panel.locator("#cm-sessions")).to_have_text("No open or active sessions")
    expect(panel.locator("#cm-challenges")).to_have_text("No challenges")
    for title in ("Running", "Open"):
        created = host.post(
            base + "/sessions", data={"title": title, "host_name": "Studio", "max_participants": 2}
        )
        assert created.ok
        session = created.json()["session_id"]
        if title == "Running":
            assert host.post(f"{base}/sessions/{session}/start").ok
    challenge = host.post(base + "/challenges", data={"title": "Seven days"})
    assert challenge.ok
    challenge_id = challenge.json()["challenge_id"]
    name = "Breath <em>study</em>"
    shared = host.post(
        base + "/marketplace/share",
        data={
            "name": name,
            "creator_name": "Studio",
            "parameters": {"beat_hz": 0, "duration_min": 5},
        },
    )
    assert shared.ok
    second = host.post(
        base + "/marketplace/share", data={"name": "Quiet", "creator_name": "Studio"}
    )
    assert second.ok
    assert host.post(
        base + "/marketplace/" + second.json()["protocol_id"] + "/rate", data={"rating": 4}
    ).ok
    nav.click()
    panel.get_by_label("Display Name").fill("Listener")
    with page.expect_response("**/community/profiles") as profile:
        panel.get_by_role("button", name="Create", exact=True).click()
    assert profile.value.ok
    expect(panel.locator("#cm-marketplace")).to_contain_text(name)
    expect(panel.locator("#cm-marketplace em")).to_have_count(0)
    expect(panel.locator("#cm-marketplace")).to_contain_text("0 Hz · 5 min · Unrated")
    expect(panel.locator("#cm-marketplace")).to_contain_text("★ 4")
    sessions = panel.locator("#cm-sessions")
    live = sessions.locator(".card").filter(has_text="Running")
    expect(live).to_contain_text("In progress")
    expect(live.get_by_role("button")).to_have_count(0)
    endpoint = f"**/community/sessions/{session}/join"
    join = sessions.get_by_role("button", name="Join", exact=True)
    page.route(endpoint, lambda route: route.abort(), times=1)
    with page.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/join")):
        join.click()
    expect(join).to_be_enabled()
    expect(sessions.locator(".card").filter(has_text="Open")).to_contain_text("1 joined")
    with page.expect_response(f"**/community/sessions/{session}/join") as joined:
        sessions.get_by_role("button", name="Join", exact=True).press("Enter")
    assert joined.value.ok and len(joined.value.json()["participants"]) == 2
    expect(sessions).to_contain_text("2 joined")
    challenges = panel.locator("#cm-challenges")
    with page.expect_response(f"**/community/challenges/{challenge_id}/join") as accepted:
        challenges.get_by_role("button", name="Join", exact=True).click()
    assert accepted.value.ok and len(accepted.value.json()["participants"]) == 1
    expect(challenges.get_by_role("button", name="Joined")).to_be_disabled()
    page.get_by_role("button", name="Dashboard", exact=True).click()
    page.get_by_role("button", name="Social", exact=True).click()
    expect(sessions.locator(".card").filter(has_text="Open")).to_contain_text("Full")
    expect(sessions.get_by_role("button")).to_have_count(0)


def content_list_and_voice_text(page: Page) -> None:
    """Read selected catalogue results and render names and command history as literal text."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Content Library", exact=True).click()
    panel = page.locator("#panel-content")
    category = panel.locator("#content-cats").get_by_role("button").first
    with page.expect_response("**/content/items?category=*") as listed:
        category.press("Enter")
    assert listed.value.ok
    first = listed.value.json()["items"][0]
    expect(category).to_contain_text(first["category"])
    expect(panel.locator("#content-browse")).to_contain_text(first["title"])
    panel.get_by_label("Search content").fill("Absent title 99999")
    panel.get_by_role("button", name="Search", exact=True).click()
    expect(panel.locator("#content-browse")).to_have_text("No items found")
    panel.get_by_role("button", name="Load", exact=True).click()
    playlists = panel.locator("#content-playlists")
    expect(playlists).to_have_text("No playlists")
    label = "Evening <em>studio</em>"
    panel.get_by_label("Playlist name").fill(label)
    with page.expect_response(
        lambda r: r.url.endswith("/content/playlists") and r.request.method == "POST"
    ) as created:
        panel.get_by_role("button", name="Create", exact=True).click()
    assert created.value.ok and created.value.json()["title"] == label
    expect(playlists).to_contain_text(label)
    expect(playlists.locator("em")).to_have_count(0)
    page.get_by_role("button", name="Voice Commands", exact=True).click()
    voice = page.locator("#panel-voicecmd")
    voice.get_by_label("Command", exact=True).fill(label)
    with page.expect_response("**/voice/command") as reply:
        voice.get_by_role("button", name="Process").click()
    assert reply.value.ok
    expect(voice.locator("#vc-response")).to_contain_text(reply.value.json()["intent"])
    expect(voice.locator("#vc-history")).to_contain_text(label)
    expect(voice.locator("em")).to_have_count(0)


def legacy_wearable(page: Page, database: Path, account: str) -> None:
    """Start with a pre-seal connection row and disconnect it without provider credentials."""
    from playwright.sync_api import expect

    # The current API deliberately does not create legacy records. This is the old on-disk
    # shape in an isolated database. Status and disconnection both go through the public API.
    record = {"provider": "oura", "user_id": account, "status": "connected"}
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            "INSERT INTO generic_store "
            "(engine, entity_type, entity_id, user_id, data_json, version, created_at, updated_at) "
            "VALUES ('hardwarev2', 'connection', ?, ?, ?, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (f"{account}:oura", account, json.dumps(record)),
        )
    page.get_by_role("button", name="Wearables v2", exact=True).click()
    providers = page.locator("#hw-providers")
    expect(providers).to_contain_text("Stored connection: unverified")
    with page.expect_response("**/hardwarev2/providers/oura/disconnect") as removed:
        providers.get_by_role("button", name="Disconnect", exact=True).press("Enter")
    assert removed.value.ok and removed.value.json()["disconnected"]
    expect(providers).to_contain_text("Stored connection: disconnected")
    expect(providers.get_by_role("button", name="Disconnect")).to_have_count(0)


def device_switch(page: Page) -> None:
    """Late, unavailable and in-flight registration results stay with their original view."""
    from playwright.sync_api import expect

    base = str(page.evaluate("location.origin")) + "/api/v1/mobile"
    devices = []
    for platform in ("ios", "web"):
        result = page.request.post(base + "/device/register", data={"platform": platform})
        assert result.ok
        devices.append(result.json()["device_id"])
    assert page.request.post(
        base + "/sync/queue",
        data={"device_id": devices[1], "resource_type": "note", "resource_id": "example"},
    ).ok
    tab = page.get_by_role("button", name="Mobile", exact=True)
    panel = page.locator("#panel-mobile")
    dashboard = page.get_by_role("button", name="Dashboard", exact=True)
    page.route("**/mobile/device/user", lambda route: route.abort(), times=1)
    tab.click()
    expect(panel.locator("#mob-devices")).to_have_text("Could not load devices.")
    tab.click()
    first, second = [panel.get_by_role("button").filter(has_text=device) for device in devices]
    status = panel.locator("#mob-sync")
    waits: list[Route] = []
    old = f"**/mobile/sync/status/{devices[0]}"
    page.route(old, waits.append, times=1)
    with page.expect_request(old):
        first.click()
    second.click()
    expect(status).to_contain_text("Pending: 1")
    with page.expect_response(old) as late:
        waits.pop().continue_()
    assert late.value.json()["pending_count"] == 0
    expect(first).not_to_have_attribute("aria-busy", "true")
    expect(status).to_contain_text("Pending: 1")
    expect(status).to_contain_text("Total queued: 1")
    page.route(old, lambda route: route.abort(), times=1)
    first.click()
    expect(status).to_have_text("Sync status unavailable.")
    first.click()
    expect(status).to_contain_text("Last queued item: --")
    saved = "**/mobile/device/register"
    page.route(saved, waits.append, times=1)
    with page.expect_request(saved):
        panel.get_by_role("button", name="Register").click()
    dashboard.click()
    with page.expect_response(saved) as completed:
        waits.pop().continue_()
    assert completed.value.ok
    expect(panel.locator("[data-action=registerDevice]")).not_to_have_attribute("aria-busy", "true")
    expect(panel.locator("#mob-device-id")).to_have_text("--")
    expect(status).to_be_empty()
    tab.click()
    expect(panel.locator("#mob-devices")).to_contain_text(completed.value.json()["device_id"])


def expansion_navigation(page: Page) -> None:
    """After rapid changes, only the selected card can replace its parameter view."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Clinical Expansion", exact=True).click()
    panel = page.locator("#panel-expansion")
    choices = panel.locator("#exp-protocols").get_by_role("button")
    first, second = choices.first, choices.nth(1)
    details = panel.locator("#exp-params")
    old = f"**/expansion/protocols/{first.get_attribute('value')}/params?*"
    new = f"**/expansion/protocols/{second.get_attribute('value')}/params?*"
    waits: list[Route] = []
    for disconnect in (False, True):
        page.route(old, waits.append, times=1)
        with page.expect_request(old):
            first.click()
        with page.expect_response(new) as selected:
            second.click()
        target = str(selected.value.json()["target_frequency_hz"])
        expect(details).to_contain_text("Target Hz: " + target.removesuffix(".0"))
        selected_text = details.inner_text()
        if disconnect:
            waits.pop().abort()
        else:
            waits.pop().continue_()
        expect(first).not_to_have_attribute("aria-busy", "true")
        expect(second).to_have_attribute("aria-pressed", "true")
        assert details.inner_text() == selected_text
    page.route(old, lambda route: route.abort(), times=1)
    first.click()
    expect(details).to_have_text("Parameters unavailable.")
    second.click()
    expect(details).to_contain_text("Duration")
    start = panel.get_by_role("button", name="Start Session")
    page.route("**/expansion/sessions/start", lambda route: route.abort(), times=1)
    start.click()
    expect(start).to_be_enabled()
    expect(panel.locator("#exp-session-id")).to_have_text("--")
    expect(panel.get_by_role("button", name="Stop")).to_be_disabled()
    expect(page.locator("#panel-notices [data-tone=error]").last).to_be_visible()


def biometric_and_voice_controls(page: Page) -> None:
    """Check the consent boundary, empty voice history entry and two signal buttons."""
    from importlib.util import find_spec

    from playwright.sync_api import expect

    origin = str(page.evaluate("location.origin"))
    history = origin + "/api/v1/voiceai/voice/history"
    page.get_by_role("button", name="Voice & AI", exact=True).click()
    panel = page.locator("#panel-voiceai")
    demo = panel.get_by_role("button", name="Run voice demo")
    status = panel.locator("#vai-biomarkers")
    profile = panel.get_by_label("Demo profile")
    expect(profile).not_to_be_editable()
    expect(panel.locator("#vai-demo-note")).to_contain_text("empty entry")
    # Keep the keyboard outline clear of the notice about the history write.
    desktop = page.viewport_size
    assert desktop is not None
    page.set_viewport_size({"width": 390, "height": 844})
    profile.focus()
    page.keyboard.press("Tab")
    expect(demo).to_be_focused()
    expect(demo).to_have_attribute("aria-describedby", "vai-demo-note")
    assert demo.evaluate("""button => {
        const note = document.getElementById(button.getAttribute('aria-describedby'));
        const style = getComputedStyle(button);
        const edge = button.getBoundingClientRect().bottom
            + parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
        return button.matches(':focus-visible') && style.outlineStyle !== 'none'
            && edge < note.getBoundingClientRect().top;
    }""")
    page.set_viewport_size(desktop)
    posts: list[str] = []
    page.on("request", lambda req: posts.append(req.url) if req.method == "POST" else None)
    page.once("dialog", lambda dialog: dialog.dismiss())
    demo.click()
    expect(demo).not_to_have_attribute("aria-busy", "true")
    expect(status).to_be_empty()
    assert posts == []
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response("**/voiceai/voice/*") as refusal:
        demo.press("Enter")
    assert refusal.value.status == 403
    expect(status).to_contain_text("Biometric consent is required")
    assert page.request.get(history).json()["history"] == []
    consent = page.request.post(
        origin + "/api/v1/privacy/consent",
        data={"purpose": "PUR-BIOMETRIC", "granted": True},
    )
    assert consent.ok
    page.once("dialog", lambda dialog: dialog.dismiss())
    demo.click()
    expect(demo).not_to_have_attribute("aria-busy", "true")
    assert posts == [refusal.value.url]
    assert page.request.get(history).json()["history"] == []
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response("**/voiceai/voice/*") as saved:
        demo.click()
    assert saved.value.ok and saved.value.request.post_data_json == {"user_id": "default"}
    expect(status).to_contain_text("No audio was supplied or measured")
    expect(status.get_by_text("No data", exact=True)).to_have_count(6)
    assert posts == [refusal.value.url, saved.value.url]
    assert page.request.get(history).json()["history"] == [saved.value.json()]

    page.get_by_role("button", name="HRV & EEG", exact=True).click()
    bio = page.locator("#panel-biometrics")
    with page.expect_response("**/biometrics/hrv/*") as heart:
        bio.get_by_role("button", name="Analyse", exact=True).click()
    with page.expect_response("**/biometrics/eeg/band_powers") as bands:
        bio.get_by_role("button", name="Analyse (simulated)").click()
    if find_spec("fluctara_engine") is None:
        assert heart.value.status == bands.value.status == 503
        expect(page.locator("#panel-notices")).to_contain_text("Rust engine not available")
    else:
        assert heart.value.ok and bands.value.ok
        expect(bio.locator("#bio-hrv-results")).to_have_text("Need more samples (have 0)")
        expect(bio.locator(".band-bar-label")).to_have_text(
            ["delta", "theta", "alpha", "beta", "gamma"]
        )
