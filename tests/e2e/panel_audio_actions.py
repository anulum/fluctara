# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Browser audio generation and transport
"""Check both audio renderers, operation replay, file integrity and user-controlled playback."""

from __future__ import annotations

import wave
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route


def audio_downloads(page: Page) -> None:
    """Generate all three WAV variants, checking duration, zero gain and playback consent."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Audio Generator", exact=True).click()
    panel = page.locator("#panel-audio")
    player = panel.locator("#audio-player")
    status = player.locator("#audio-status")
    link = panel.get_by_role("link", name="Download WAV")
    for mode in ("Binaural", "Isochronic", "Noise"):
        tab = panel.get_by_role("button", name=mode, exact=True)
        tab.press("Enter")
        expect(tab).to_have_attribute("aria-pressed", "true")
        section = panel.locator("#audio-" + mode.lower())
        duration = section.get_by_label("Duration (s)")
        generate = section.get_by_role("button", name="Generate")
        duration.fill("0")
        generate.click()
        expect(link).to_be_hidden()
        duration.fill("0.2")
        if mode != "Noise":
            section.get_by_label("Amplitude").press("Home")
        with page.expect_response(f"**/audio/{mode.lower()}") as rendered:
            generate.click()
        assert rendered.value.status in (200, 202)
        assert rendered.value.headers["x-fluctara-operation-id"]
        expect(link).to_be_visible(timeout=60_000)
        with page.expect_download() as downloaded:
            link.click()
        file = downloaded.value
        assert file.suggested_filename.startswith(f"fluctara_{mode.lower()}_")
        with wave.open(str(file.path()), "rb") as sound:
            frames = sound.getnframes()
            assert frames == sound.getframerate() // 5
            data = sound.readframes(frames)
            assert len(data) == frames * sound.getnchannels() * sound.getsampwidth()
            assert any(data) == (mode == "Noise")
        expect(status).to_have_text("Ready")
        expect(player.get_by_label("Position (s)", exact=True)).to_have_attribute("max", "0.2")
        if mode == "Binaural":
            player.get_by_label("Playback volume (%)", exact=True).press("Home")
            player.get_by_role("button", name="Play", exact=True).press("Enter")
            expect(status).to_have_text("Finished", timeout=15_000)
            expect(player.get_by_role("button", name="Stop")).to_be_disabled()
        expect(generate).to_be_enabled()
    panel.get_by_role("button", name="Mix", exact=True).click()
    expect(link).to_be_hidden()
    expect(player).to_be_hidden()


def protocol_choices_and_wav(page: Page) -> None:
    """Download a real generator response and check the session follows the latest selection."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Protocols", exact=True).click()
    panel = page.locator("#panel-protocols")
    choices = panel.locator("#proto-types")
    expect(choices.get_by_role("button")).to_have_count(8)
    choices.get_by_role("button", name="Gamma Show details", exact=True).press("Space")
    expect(panel.locator("#proto-info")).to_contain_text("Contraindications")
    panel.get_by_label("Duration (s)").fill("1")
    with page.expect_response("**/protocols/gamma/generate") as rendered:
        panel.get_by_role("button", name="Generate Audio").click()
    assert rendered.value.status in (200, 202)
    assert rendered.value.headers["x-fluctara-operation-id"]
    with page.expect_download() as saved:
        panel.get_by_role("link", name="Download gamma audio (WAV)").click()
    assert saved.value.suggested_filename == "fluctara-gamma.wav"
    with wave.open(str(saved.value.path()), "rb") as sound:
        assert sound.getnframes() == sound.getframerate()
    choices.get_by_role("button", name="Iaf").click()
    expect(panel.locator("#proto-info")).to_contain_text("Individual Alpha Frequency")
    expect(panel.get_by_role("link")).to_have_count(0)
    expect(panel.get_by_role("button", name="Generate Audio")).to_have_count(0)
    start = panel.get_by_role("button", name="Start Session")
    stop = panel.get_by_role("button", name="Stop Session")
    expect(stop).to_be_disabled()
    with page.expect_response("**/protocols/sessions/start") as created:
        start.click()
    assert created.value.ok and created.value.json()["protocol_type"] == "iaf"
    session = created.value.json()["session_id"]
    expect(panel.locator("#proto-session-id")).to_have_text(session)
    expect(start).to_be_disabled()
    with page.expect_response(f"**/protocols/sessions/{session}/stop") as stopped:
        stop.press("Enter")
    assert stopped.value.ok and stopped.value.json()["ended_at"]
    expect(start).to_be_enabled()
    expect(stop).to_be_disabled()
    expect(panel.locator("#proto-session-id")).to_have_text("--")


def lost_render_reply(page: Page) -> None:
    """Use a real server operation, drop its first reply, then recover the same WAV."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Audio Generator", exact=True).click()
    panel = page.locator("#panel-audio")
    panel.get_by_role("button", name="Noise", exact=True).click()
    form = panel.locator("#audio-noise")
    form.get_by_label("Duration (s)").fill("0.2")
    submit = form.get_by_role("button", name="Generate")
    link = panel.get_by_role("link", name="Download WAV")
    admitted: list[str] = []

    def lose_reply(route: Route) -> None:
        """Let the request commit on the real server before simulating a lost connection."""
        result = route.fetch()
        try:
            assert result.status in (200, 202)
            admitted.append(result.headers["x-fluctara-operation-id"])
        finally:
            result.dispose()
            route.abort("connectionreset")

    endpoint = "**/api/v1/audio/noise"
    page.route(endpoint, lose_reply, times=1)
    submit.click()
    expect(submit).to_be_enabled(timeout=60_000)
    assert len(admitted) == 1
    expect(link).to_be_hidden()
    with page.expect_response(endpoint) as recovered:
        submit.press("Enter")
    assert recovered.value.status in (200, 202)
    assert recovered.value.headers["x-fluctara-operation-id"] == admitted[0]
    expect(link).to_be_visible(timeout=60_000)
    operations = page.request.get(
        str(page.evaluate("location.origin")) + "/api/v1/audio/operations"
    )
    assert operations.ok
    assert [item["operation_id"] for item in operations.json()["operations"]] == admitted
    with page.expect_response(endpoint) as repeated:
        submit.click()
    assert repeated.value.status in (200, 202)
    assert repeated.value.headers["x-fluctara-operation-id"] != admitted[0]
    expect(link).to_be_visible(timeout=60_000)


def pause_resume_download(page: Page) -> None:
    """A silent WAV stays under explicit play, pause, seek, gain and stop controls."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Audio Generator", exact=True).click()
    panel = page.locator("#panel-audio")
    form = panel.locator("#audio-binaural")
    form.get_by_label("Amplitude").press("Home")
    form.get_by_label("Duration (s)").fill("8")
    form.get_by_role("button", name="Generate").click()
    player = panel.get_by_role("group", name="Generated audio")
    status = player.locator("#audio-status")
    expect(status).to_have_text("Ready", timeout=60_000)
    volume = player.get_by_label("Playback volume (%)", exact=True)
    volume.press("Home")
    play = player.get_by_role("button", name="Play", exact=True)
    stop = player.get_by_role("button", name="Stop")
    # A rapid Stop can arrive in the same event turn as Play, before decoding.
    player.evaluate(
        """root => {
            root.querySelector('#audio-play').click();
            root.querySelector('#audio-stop').click();
        }"""
    )
    expect(status).to_have_text("Stopped")
    expect(stop).to_be_disabled()
    play.click()
    expect(status).to_have_text("Playing", timeout=15_000)
    volume.press("ArrowRight")
    expect(player.locator("#audio-volume-value")).to_have_text("1")
    player.get_by_role("button", name="Pause").click()
    expect(status).to_have_text("Paused")
    seek = player.get_by_label("Position (s)", exact=True)
    seek.press("End")
    expect(seek).to_have_value("8")
    play.press("Space")
    expect(status).to_have_text("Playing", timeout=15_000)
    stop.click()
    expect(status).to_have_text("Stopped")
    expect(seek).to_have_value("0")
    expect(stop).to_be_disabled()
    seek.press("ArrowRight")
    expect(seek).to_have_value("0.01")
    play.click()
    expect(status).to_have_text("Playing", timeout=15_000)
    panel.get_by_role("button", name="Noise", exact=True).click()
    expect(player).to_be_hidden()
    assert panel.locator("#audio-download").get_attribute("href") is None


def local_synthesis(page: Page) -> None:
    """Download PCM from the packaged WebAssembly synthesizer without a remote render."""
    from playwright.sync_api import expect

    writes: list[str] = []
    page.on("request", lambda req: writes.append(req.method) if req.method == "POST" else None)
    page.get_by_role("button", name="Audio Generator", exact=True).click()
    panel = page.locator("#panel-audio")
    for mode, channels in (("Binaural", 2), ("Isochronic", 1)):
        panel.get_by_role("button", name=mode, exact=True).click()
        form = panel.locator("#audio-" + mode.lower())
        form.get_by_label("Duration (s)").fill("0.5")
        form.get_by_role("button", name="Generate").click()
        expect(panel.locator("#audio-status")).to_have_text("Ready", timeout=30_000)
        with page.expect_download() as saved:
            panel.get_by_role("link", name="Download WAV").click()
        with wave.open(str(saved.value.path()), "rb") as sound:
            assert sound.getnchannels() == channels
            assert sound.getnframes() == sound.getframerate() // 2
            samples = sound.readframes(sound.getnframes())
            assert len(samples) == sound.getnframes() * channels * 2
            assert any(samples)
    assert writes == []


def protocol_navigation(page: Page) -> None:
    """A late detail or download cannot belong to a selection made afterwards."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Protocols", exact=True).click()
    panel = page.locator("#panel-protocols")
    details = panel.locator("#proto-info")
    gamma = panel.get_by_role("button", name="Gamma Show details", exact=True)
    iaf = panel.get_by_role("button", name="Iaf")
    render = panel.get_by_role("button", name="Generate Audio")
    duration = panel.get_by_label("Duration (s)")
    expect(render).to_be_visible()
    duration.fill("0")
    render.click()
    assert duration.evaluate("(input) => input.validity.rangeUnderflow")
    duration.fill("1")
    waits: list[Route] = []
    info = "**/protocols/info/gamma"
    generate = "**/protocols/gamma/generate"
    for endpoint, control in ((info, gamma), (generate, render)):
        for disconnect in (False, True):
            gamma.click()
            expect(render).to_be_visible()
            expect(gamma).not_to_have_attribute("aria-busy", "true")
            page.route(endpoint, waits.append, times=1)
            button = control.element_handle()
            with page.expect_request(endpoint):
                control.click()
            iaf.click()
            expect(details).to_contain_text("Individual Alpha Frequency")
            if disconnect:
                waits.pop().abort()
            else:
                with page.expect_response(endpoint) as reply:
                    waits.pop().continue_()
                assert reply.value.ok
            page.wait_for_function("b => !b.hasAttribute('aria-busy')", arg=button)
            button.dispose()
            expect(panel.get_by_role("link")).to_have_count(0)
            expect(details).to_contain_text("Individual Alpha Frequency")
            expect(page.locator("#panel-notices")).to_be_empty()

    page.route(info, lambda route: route.abort(), times=1)
    gamma.click()
    expect(details).to_have_text("Could not load protocol details.")
    gamma.click()
    expect(render).to_be_visible()
    page.route(generate, lambda route: route.abort(), times=1)
    render.click()
    expect(render).to_be_enabled()
    expect(panel.get_by_role("link")).to_have_count(0)
    expect(page.locator("#panel-notices [data-tone=error]").last).to_be_visible()
    render.click()
    expect(panel.get_by_role("link", name="Download gamma audio (WAV)")).to_be_visible()
    page.get_by_role("button", name="Dashboard", exact=True).click()
    expect(panel.locator("#proto-result")).to_be_empty()


def audio_navigation(page: Page) -> None:
    """Changing modes during the policy check or a render keeps the new mode empty."""
    from playwright.sync_api import expect

    page.get_by_role("button", name="Audio Generator", exact=True).click()
    panel = page.locator("#panel-audio")
    first = panel.locator("#audio-binaural")
    first.get_by_label("Duration (s)").fill("0.2")
    generate = first.locator("button[data-action=generate]")
    waits: list[Route] = []
    renders: list[str] = []
    page.on("request", lambda req: renders.append(req.url) if req.method == "POST" else None)
    page.route(page.url, waits.append, times=1)
    with page.expect_request(lambda req: req.method == "HEAD"):
        generate.click()
    panel.get_by_role("button", name="Noise", exact=True).click()
    waits.pop().abort()
    expect(generate).to_be_enabled()
    assert not renders
    for disconnect in (False, True):
        panel.get_by_role("button", name="Binaural", exact=True).click()
        endpoint = "**/audio/binaural"
        page.route(endpoint, waits.append, times=1)
        with page.expect_request(endpoint):
            generate.click()
        panel.get_by_role("button", name="Noise", exact=True).click()
        if disconnect:
            waits.pop().abort()
        else:
            with page.expect_response(endpoint) as reply:
                waits.pop().continue_()
            assert reply.value.ok
        expect(generate).to_be_enabled()
        assert panel.locator("#audio-download").get_attribute("href") is None
        expect(panel.locator("#audio-player")).to_be_hidden()
        expect(page.locator("#panel-notices")).to_be_empty()
    assert len(renders) == 2


def released_operation(page: Page) -> None:
    """A terminal server failure must free the retry slot even if its first reply was lost."""
    url = str(page.evaluate("location.origin")) + "/api/v1/audio/operations/"
    endpoint = "**/audio/generative"
    # This disposable server has no optional generative model. The real worker
    # releases the reservation, and a replay returns its recorded failure.
    generate = """() => window.api.binary('/api/v1/audio/generative', {duration_s: 0.2})
        .then(() => 'unexpected audio', error => error.message)"""
    operations: list[str] = []

    def lost_admission(route: Route) -> None:
        """Drop the response only after the application has accepted a real job."""
        result = route.fetch()
        try:
            assert result.status in (202, 503)
            operations.append(result.headers["x-fluctara-operation-id"])
        finally:
            result.dispose()
            route.abort("connectionreset")

    page.route(endpoint, lost_admission, times=1)
    assert "Failed to fetch" in page.evaluate(generate)
    assert len(operations) == 1
    status = page.request.get(url + operations[0] + "?wait=15")
    assert status.ok
    if status.json()["state"] != "released":
        status = page.request.get(url + operations[0] + "?wait=15")
    assert status.ok and status.json()["state"] == "released"
    reason = status.json()["failure"]["detail"]
    assert reason == "Generative model is not configured"
    with page.expect_response(endpoint) as replay:
        assert page.evaluate(generate) == f"409: {reason}"
    assert replay.value.headers["x-fluctara-operation-id"] == operations[0]
    assert replay.value.headers["x-fluctara-operation-state"] == "released"
    for _ in range(2):
        with page.expect_response(endpoint) as retry:
            error = page.evaluate(generate)
        assert retry.value.status in (202, 503)
        assert error in (f"503: {reason}", "Generation ended without a file. Try again.")
        operation = retry.value.headers["x-fluctara-operation-id"]
        assert operation not in operations
        operations.append(operation)
        assert page.request.get(url + operation).json()["state"] == "released"


def concurrent_downloads(page: Page) -> None:
    """Distinct renders stay independent. A stem archive cannot be played as a WAV."""
    downloads = page.evaluate(
        """() => Promise.all([0.2, 0.4].map(async duration_s => {
            const file = await window.api.binary('/api/v1/audio/noise', {duration_s});
            return [file.type, await file.slice(0, 4).text(), file.size];
        }))"""
    )
    assert [item[:2] for item in downloads] == [["audio/wav", "RIFF"]] * 2
    assert downloads[0][2] < downloads[1][2]
    error = page.evaluate(
        """() => window.api.binary('/api/v1/audio/multichannel', {
            duration_s: 0.2, carriers: [
                {type: 'binaural', carrier_hz: 400, beat_hz: 10, amplitude: 0}
            ]
        }).then(() => 'unexpected audio', error => error.message)"""
    )
    assert error == "The response was not a WAV file."
    operations = page.request.get(
        str(page.evaluate("location.origin")) + "/api/v1/audio/operations"
    )
    assert operations.ok
    records = operations.json()["operations"]
    assert len({record["operation_id"] for record in records}) == 3
    assert all(record["state"] == "completed" for record in records)


def sign_out_during_render(page: Page, account: str) -> None:
    """Signing out during generation must discard the previous account's file."""
    from playwright.sync_api import expect

    page.evaluate("value => localStorage.setItem('fluctara_token', value)", account)
    page.get_by_role("button", name="Audio Generator", exact=True).click()
    panel = page.locator("#panel-audio")
    panel.get_by_role("button", name="Noise", exact=True).click()
    form = panel.locator("#audio-noise")
    form.get_by_label("Duration (s)").fill("0.2")
    submit = form.get_by_role("button", name="Generate")
    endpoint = "**/audio/noise"
    wait: list[Route] = []
    page.route(endpoint, wait.append, times=1)
    with page.expect_request(endpoint):
        submit.click()
    page.evaluate("localStorage.removeItem('fluctara_token')")
    with page.expect_response(endpoint) as accepted:
        wait.pop().continue_()
    assert accepted.value.ok
    expect(submit).to_be_enabled()
    expect(page.locator("#panel-notices")).to_contain_text("Account changed")
    expect(panel.locator("#audio-player")).to_be_hidden()
    assert panel.locator("#audio-download").get_attribute("href") is None
