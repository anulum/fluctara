# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account and operator panel workflows
"""Verify authenticated membership, alerts, installation and operator controls."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route


def tenant_selection(page: Page) -> None:
    """Open the selected tenant, including a member and a real usage audit entry."""
    from playwright.sync_api import expect

    server_url = str(page.evaluate("location.origin"))
    page.get_by_role("button", name="Tenants", exact=True).click()
    panel = page.locator("#panel-multitenant")
    name = "Local <em>lab</em>"
    panel.get_by_label("Organisation name").fill(name)
    panel.get_by_label("Organisation slug").fill("local-lab")
    panel.get_by_label("Plan").select_option("free")
    with page.expect_response(
        lambda response: response.url.endswith("/tenants/") and response.request.method == "POST"
    ) as made:
        panel.get_by_role("button", name="Create").click()
    assert made.value.ok
    tenant = made.value.json()["tenant_id"]
    url = server_url + "/api/v1/tenants/" + tenant
    choice = panel.get_by_role("button").filter(has_text=name)
    choice.click()
    detail = panel.locator("#mt-detail")
    expect(detail).to_contain_text("No members")
    expect(detail).to_contain_text("No entries")
    assert page.request.patch(url, data={"plan": "starter", "custom_domain": "lab.invalid"}).ok
    assert page.request.post(url + "/members", data={"user_id": "sample-member"}).ok
    assert page.request.post(url + "/usage?metric=reports").ok
    page.get_by_role("button", name="Tenants", exact=True).click()
    expect(choice).to_contain_text("lab.invalid")
    choice.press("Space")
    expect(detail).to_contain_text("Plan: starter")
    expect(detail).to_contain_text(name)
    expect(detail).to_contain_text(tenant)
    expect(detail).to_contain_text("sample-member")
    expect(detail).to_contain_text("usage/reports")
    expect(detail).not_to_contain_text("undefined")
    expect(panel.locator("em")).to_have_count(0)


def notification_actions(page: Page) -> None:
    """Mark one in-app entry by ID, then clear the remaining unread count."""
    from playwright.sync_api import expect

    server_url = str(page.evaluate("location.origin"))
    base = server_url + "/api/v1/notifications"
    ids = []
    nav = page.get_by_role("button", name="Alerts", exact=True)
    nav.click()
    panel = page.locator("#panel-notifications")
    expect(panel.locator("#notif-list")).to_have_text("No notifications")
    for protocol, priority in (("Studio", "high"), ("Focus", "medium"), ("Evening", "low")):
        sent = page.request.post(
            base + "/send",
            data={
                "template_id": "session_complete",
                "context": {"protocol": protocol, "duration_min": 10},
                "priority": priority,
                "channels": ["in_app"],
            },
        )
        assert sent.ok
        ids.append(sent.json()["notification_id"])
    nav.click()
    unread = panel.locator("#notif-unread")
    expect(unread).to_have_text("3 unread")
    notices = panel.locator("#notif-list .card")
    expect(notices.filter(has_text="Studio")).to_have_css("border-left-color", "rgb(239, 68, 68)")
    expect(notices.filter(has_text="Focus")).to_have_css("border-left-color", "rgb(245, 158, 11)")
    expect(notices.filter(has_text="Evening")).to_have_css("border-left-color", "rgb(6, 182, 212)")
    with page.expect_response(f"**/notifications/{ids[0]}/read") as first:
        panel.locator(".card").filter(has_text="Studio").get_by_role("button").press("Space")
    assert first.value.ok and first.value.json()["read"]
    expect(unread).to_have_text("2 unread")
    expect(panel.get_by_role("button", name="Mark read", exact=True)).to_have_count(2)
    with page.expect_response("**/notifications/read_all") as all_read:
        panel.get_by_role("button", name="Mark All Read").click()
    assert all_read.value.ok and all_read.value.json()["marked_read"] == 2
    expect(unread).to_have_text("0 unread")
    with page.expect_response("**/api/v1/notifications") as refreshed:
        panel.get_by_role("button", name="Load", exact=True).click()
    assert refreshed.value.ok
    assert all(n["read_at"] for n in refreshed.value.json()["notifications"])
    expect(panel.get_by_role("button", name="Mark read", exact=True)).to_have_count(0)


def marketplace_records(page: Page) -> None:
    """A local catalogue entry keeps its installation state after a search or revisit."""
    from playwright.sync_api import expect

    server_url = str(page.evaluate("location.origin"))
    base = server_url + "/api/v1/marketplace"
    dev = page.request.post(base + "/developers", data={"display_name": "Studio"})
    assert dev.ok
    name = "Panel 'ambient' <em>theme</em>"
    record = page.request.post(
        base + "/plugins",
        data={"developer_id": dev.json()["developer_id"], "name": name, "description": "Sample"},
    )
    assert record.ok
    key = record.json()["plugin_id"]
    paid = page.request.post(
        base + "/plugins",
        data={
            "developer_id": dev.json()["developer_id"],
            "name": "Local contrast viewer",
            "description": "Local sample",
            "pricing": "paid",
            "price_cents": 125,
        },
    )
    assert paid.ok
    nav = page.get_by_role("button", name="Marketplace", exact=True)
    nav.click()
    panel = page.locator("#panel-marketplace")
    query = panel.get_by_label("Search plugins")
    search = panel.get_by_role("button", name="Search", exact=True)
    results = panel.locator("#mp-results")
    query.fill("absent-local-extension")
    search.click()
    expect(results).to_have_text("No results")
    query.fill("contrast")
    search.click()
    expect(results).to_contain_text("$1.25")
    query.fill("ambient")
    page.route("**/marketplace/search?*", lambda route: route.abort(), times=1)
    with page.expect_event("requestfailed", predicate=lambda r: "/marketplace/search?" in r.url):
        search.click()
    expect(page.locator("#panel-notices [data-tone='error']").last).to_be_visible()
    search.click()
    expect(results).to_contain_text(name)
    expect(results.locator("em")).to_have_count(0)
    install = results.get_by_role("button", name="Install", exact=True)
    page.route(f"**/plugins/{key}/install", lambda route: route.abort(), times=1)
    with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/install")):
        install.click()
    expect(install).to_be_enabled()
    with page.expect_response(f"**/plugins/{key}/install") as saved:
        results.get_by_role("button", name="Install", exact=True).press("Enter")
    assert saved.value.ok and saved.value.json()["plugin_id"] == key
    installed = results.get_by_role("button", name="Installed")
    expect(installed).to_be_disabled()
    page.get_by_role("button", name="Dashboard", exact=True).click()
    with page.expect_response("**/marketplace/installs") as records:
        nav.click()
    assert records.value.ok and [i["plugin_id"] for i in records.value.json()["installs"]] == [key]
    search.click()
    expect(installed).to_be_disabled()
    expect(panel.locator(f'button[data-plugin="{key}"]:enabled')).to_have_count(0)
    expect(panel.locator("#mp-results")).to_contain_text("Free")


def federated_round(page: Page) -> None:
    """An operator sees actual membership and privacy terms for the round being opened."""
    from playwright.sync_api import expect

    base = str(page.evaluate("location.origin")) + "/api/v1/federated"
    tab = page.get_by_role("button", name="Federated ML", exact=True)
    dashboard = page.get_by_role("button", name="Dashboard", exact=True)
    panel = page.locator("#panel-federated")
    waits: list[Route] = []
    index = "**/federated/experiments"
    for disconnect in (False, True):
        page.route(index, waits.append, times=1)
        with page.expect_request(index):
            tab.click()
        dashboard.click()
        if disconnect:
            with page.expect_event(
                "requestfailed", predicate=lambda r: r.url.endswith("/federated/experiments")
            ):
                waits.pop().abort()
        else:
            with page.expect_response(index) as records:
                waits.pop().continue_()
            assert records.value.ok
        expect(panel.locator("#fl-create")).to_have_class("card hidden")
        expect(panel.locator("#fl-experiments")).to_have_text("Loading experiments…")
    tab.click()
    expect(panel.locator("#fl-participants")).to_have_text("No participants")
    expect(panel.locator("#fl-experiments")).to_have_text("No experiments")
    create = panel.get_by_role("button", name="Create experiment")
    create.click()
    expect(panel.get_by_label("Experiment name")).to_be_focused()
    panel.get_by_label("Experiment name").fill("Waiting")
    panel.get_by_label("Minimum participants").fill("0")
    create.click()
    expect(panel.get_by_label("Minimum participants")).to_be_focused()
    panel.get_by_label("Minimum participants").fill("2")
    page.route(index, waits.append, times=1)
    with page.expect_request(index):
        create.press("Enter")
    dashboard.click()
    with page.expect_response(index) as draft:
        waits.pop().continue_()
    assert draft.value.ok and draft.value.json()["min_participants"] == 2
    trigger = panel.locator("[data-action=createExperiment]")
    expect(trigger).not_to_have_attribute("aria-busy", "true")
    expect(page.locator("#panel-notices")).not_to_contain_text("Experiment created")
    tab.click()
    expect(panel.locator("#fl-experiments")).to_contain_text("Waiting")
    panel.get_by_label("Experiment name").fill("Local cohort")
    panel.get_by_label("Minimum participants").fill("1")
    with page.expect_response(
        lambda r: r.url.endswith("/federated/experiments") and r.request.method == "POST"
    ) as selected:
        create.click()
    assert selected.value.ok
    experiment = selected.value.json()["experiment_id"]
    expect(panel.locator("#fl-experiments")).to_contain_text("Local cohort")
    label = "Local <em>member</em>"
    member = page.request.post(base + "/participants", data={"display_name": label})
    assert member.ok
    assert page.request.post(
        f"{base}/experiments/{experiment}/join",
        params={"participant_id": member.json()["participant_id"]},
    ).ok
    tab.click()
    expect(panel.locator("#fl-participants")).to_contain_text(label)
    expect(panel.locator("#fl-participants em")).to_have_count(0)
    cards = panel.locator("#fl-experiments .card")
    waiting = cards.filter(has_text="Waiting")
    expect(waiting.get_by_role("button", name="Start Round")).to_be_disabled()
    ready = cards.filter(has_text="Local cohort")
    page.route("**/experiments/*/privacy", lambda route: route.abort(), times=1)
    ready.get_by_role("button", name="View privacy").click()
    expect(panel.locator("#fl-privacy")).to_contain_text("Privacy report unavailable.")
    with page.expect_response(f"**/experiments/{experiment}/privacy") as privacy:
        ready.get_by_role("button", name="View privacy").press("Space")
    assert privacy.value.ok and privacy.value.json()["rounds_apply_dp"] is False
    expect(panel.locator("#fl-privacy")).to_contain_text("do not apply differential privacy")
    expect(panel.locator("#fl-privacy")).to_contain_text("Privacy mechanism · none")
    expect(panel.locator("#fl-privacy")).to_contain_text("/api/v1/federated/stats/private")
    start = ready.get_by_role("button", name="Start Round")
    page.route("**/experiments/*/rounds/start", lambda route: route.abort(), times=1)
    with page.expect_event(
        "requestfailed", predicate=lambda req: req.url.endswith("/rounds/start")
    ):
        start.click()
    expect(start).to_be_enabled()
    endpoint = f"**/experiments/{experiment}/rounds/start"
    page.route(endpoint, waits.append, times=1)
    with page.expect_request(endpoint):
        start.click()
    dashboard.click()
    with page.expect_response(endpoint) as started:
        waits.pop().continue_()
    assert started.value.ok and started.value.json()["experiment_id"] == experiment
    expect(ready.get_by_text("Start Round", exact=True)).not_to_have_attribute("aria-busy", "true")
    expect(ready).to_contain_text("0 rounds")
    tab.click()
    expect(ready).to_contain_text("1 round")
    with page.expect_response(endpoint) as again:
        start.click()
    assert again.value.ok
    assert again.value.json()["round_id"] != started.value.json()["round_id"]
    expect(ready).to_contain_text("2 rounds")
    expect(waiting).to_contain_text("0 rounds")
    participant = member.json()["participant_id"]
    assert page.request.post(f"{base}/participants/{participant}/revoke").ok
    tab.click()
    expect(panel.locator("#fl-participants")).to_contain_text("Revoked")
    expect(start).to_be_disabled()
    page.get_by_role("button", name="Dashboard", exact=True).click()
    page.route("**/federated/experiments", lambda route: route.abort(), times=1)
    tab.click()
    expect(panel.locator("#fl-experiments")).to_have_text("Could not load experiments.")
    expect(create).to_be_hidden()


def stored_tenant_cards(page: Page, database: Path, account: str) -> None:
    """Open rich stored tenants and ensure an old answer cannot replace a later selection."""
    from playwright.sync_api import expect
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from fluctara.db.engine import sqlite_url_for_path
    from fluctara.multitenant.orm_tenants import ORMTenantStore
    from fluctara.multitenant.suite import Tenant

    # The HTTP create route persists only name and owner. Store the richer public
    # Tenant shape to exercise the additional metadata exposed by the list route.
    engine = create_engine(sqlite_url_for_path(database))
    try:
        # Each public mutation commits its transaction.
        with Session(engine) as db:
            store = ORMTenantStore(db)
            for slug, active in (("current", True), ("former", False)):
                entry = store.create_tenant(slug.title(), account)
                data = Tenant(entry["tenant_id"], entry["name"], slug, active=active)
                assert store.update_tenant(data.tenant_id, asdict(data)) is not None
    finally:
        engine.dispose()
    page.get_by_role("button", name="Tenants", exact=True).click()
    panel = page.locator("#panel-multitenant")
    current = panel.get_by_role("button").filter(has_text="Slug: current")
    former = panel.get_by_role("button").filter(has_text="Slug: former")
    expect(current).to_contain_text("Max members: 5")
    current.click()
    detail = panel.locator("#mt-detail")
    expect(detail.get_by_text("Active", exact=True)).to_be_visible()
    delayed: list[Route] = []
    page.route("**/tenants/*/members", delayed.append, times=1)
    with page.expect_request("**/tenants/*/members"):
        current.click()
    former.click()
    expect(detail.get_by_text("Inactive", exact=True)).to_be_visible()
    with page.expect_response("**/tenants/*/members") as old:
        delayed.pop().continue_()
    assert old.value.ok
    expect(current).not_to_have_attribute("aria-busy", "true")
    expect(detail.get_by_text("Inactive", exact=True)).to_be_visible()
    expect(detail).not_to_contain_text("Current")
    page.route("**/tenants/*/members", lambda route: route.abort(), times=1)
    current.click()
    expect(detail).to_have_text("Could not load the selected organisation.")
    current.click()
    expect(detail.get_by_text("Active", exact=True)).to_be_visible()


def in_app_score_alerts(page: Page) -> None:
    """Create, evaluate and delete one local rule, leaving other alert types alone."""
    from playwright.sync_api import expect

    nav = page.get_by_role("button", name="Alerts", exact=True)
    nav.click()
    panel = page.locator("#panel-notifications")
    rules = panel.locator("#notif-scores")
    expect(rules).to_have_text("No score alerts")
    name = panel.get_by_label("Alert name")
    minimum = panel.get_by_label("Minimum score")
    add = panel.get_by_role("button", name="Save alert")
    add.click()
    expect(name).to_be_focused()
    label = "Practice <em>score</em>"
    name.fill(label)
    minimum.fill("-1")
    add.click()
    expect(minimum).to_be_focused()
    minimum.fill("0")
    page.route("**/notifications/rules", lambda route: route.abort(), times=1)
    add.click()
    expect(page.locator("#panel-notices [data-tone=error]").last).to_be_visible()
    expect(rules).to_have_text("No score alerts")
    expect(add).not_to_have_attribute("aria-busy", "true")
    with page.expect_response(
        lambda r: r.url.endswith("/notifications/rules") and r.request.method == "POST"
    ) as saved:
        add.click()
    assert saved.value.ok
    rule = saved.value.json()
    assert rule["channels"] == ["in_app"]
    assert rule["conditions"] == [{"metric": "score", "operator": "gte", "threshold": 0}]
    expect(rules).to_contain_text("Score ≥ 0")
    expect(rules.locator("em")).to_have_count(0)
    base = str(page.evaluate("location.origin")) + "/api/v1/notifications/rules"
    outcome = page.request.post(base + "/evaluate", data={"metrics": {"score": 0}})
    assert outcome.ok and len(outcome.json()["fired"]) == 1
    other = page.request.post(
        base,
        data={
            "name": "Unrelated",
            "conditions": [{"metric": "duration", "operator": "gt", "threshold": 10}],
            "template_id": "session_complete",
            "channels": ["in_app"],
        },
    )
    assert other.ok
    nav.click()
    expect(panel.locator("#notif-list")).to_contain_text("EVS score hit")
    expect(rules).not_to_contain_text("Unrelated")
    remove = rules.get_by_role("button", name="Delete alert " + label, exact=True)
    page.once("dialog", lambda dialog: dialog.dismiss())
    remove.click()
    assert len(page.request.get(base).json()["rules"]) == 2
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(base + "/" + rule["rule_id"]) as deleted:
        remove.press("Enter")
    assert deleted.value.ok and deleted.value.json()["deleted"]
    expect(rules).to_have_text("No score alerts")
    assert [r["name"] for r in page.request.get(base).json()["rules"]] == ["Unrelated"]
    page.route("**/notifications/rules", lambda route: route.abort(), times=1)
    nav.click()
    expect(rules).to_have_text("Could not load score alerts.")
    nav.click()
    expect(rules).to_have_text("No score alerts")


def marketplace_reentry(page: Page) -> None:
    """A pending install is unique across cards and survives leaving its panel."""
    from playwright.sync_api import expect

    base = str(page.evaluate("location.origin")) + "/api/v1/marketplace"
    developer = page.request.post(base + "/developers", data={"display_name": "Portable"})
    assert developer.ok
    plugins = []
    for name in ("First local instrument", "Second local instrument"):
        created = page.request.post(
            base + "/plugins",
            data={
                "developer_id": developer.json()["developer_id"],
                "name": name,
                "description": "Local free instrument",
            },
        )
        assert created.ok
        plugins.append(created.json()["plugin_id"])

    tab = page.get_by_role("button", name="Marketplace", exact=True)
    dashboard = page.get_by_role("button", name="Dashboard", exact=True)
    panel = page.locator("#panel-marketplace")
    search = panel.get_by_role("button", name="Search", exact=True)
    query = panel.get_by_label("Search plugins")
    installs = "**/marketplace/installs"
    waits: list[Route] = []
    # Retain the same interception until both real requests have been handled.
    # Replacing the last route while a read is pending can release it in Chromium.
    page.route(installs, waits.append)
    with page.expect_request(installs):
        tab.click()
    query.fill("instrument")
    search.click()
    result = panel.locator("#mp-results")
    expect(result.get_by_role("button", name="Checking…").first).to_be_disabled()
    with page.expect_request(installs):
        tab.click()
    assert len(waits) == 2
    waits.pop().abort()
    search.click()
    unknown = result.get_by_role("button", name="Status unavailable").first
    expect(unknown).to_be_disabled()
    with page.expect_response(installs) as old:
        waits.pop().continue_()
    assert old.value.ok
    page.unroute(installs)
    expect(unknown).to_be_disabled()
    tab.click()
    for number, key in enumerate(plugins):
        search.click()
        expect(search).not_to_have_attribute("aria-busy", "true")
        copies = panel.locator(f'button[data-plugin="{key}"]')
        install = result.locator(f'button[data-plugin="{key}"]')
        expect(install).to_be_enabled()
        path = f"**/marketplace/plugins/{key}/install"
        page.route(path, waits.append, times=1)
        with page.expect_request(path):
            install.click()
        expect(copies.first).to_have_text("Installing…")
        expect(copies.first).to_be_disabled()
        expect(panel.locator(f'button[data-plugin="{key}"]:enabled')).to_have_count(0)
        dashboard.click()
        if number == 0:
            tab.click()
            search.click()
            expect(install).to_have_text("Installing…")
        with page.expect_response(path) as completed:
            waits.pop().continue_()
        assert completed.value.ok and completed.value.json()["plugin_id"] == key
        if number == 1:
            tab.click()
            search.click()
        expect(install).to_have_text("Installed")
        expect(install).to_be_disabled()
    records = page.request.get(base + "/installs")
    assert records.ok
    assert sorted(row["plugin_id"] for row in records.json()["installs"]) == sorted(plugins)
