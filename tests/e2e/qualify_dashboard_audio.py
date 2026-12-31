# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dashboard download with playback disabled
"""Verify the download fallback with Firefox's own Web Audio preference switched off.

Run with the browser dependencies and Firefox installed using
``python -m pytest tests/e2e/qualify_dashboard_audio.py``. The main dashboard
tests cover transport controls on Chromium with Web Audio available.
"""

from __future__ import annotations

import wave

from playwright.sync_api import expect, sync_playwright

from tests.e2e.test_panel_smoke import auth_token as auth_token
from tests.e2e.test_panel_smoke import server_url as server_url


def test_dashboard_audio_download_without_web_audio(server_url: str, auth_token: str) -> None:
    """Serve a real silent WAV, request playback and download the same file after refusal."""
    with sync_playwright() as runtime:
        browser = runtime.firefox.launch(
            headless=True, firefox_user_prefs={"dom.webaudio.enabled": False}
        )
        try:
            page = browser.new_page(extra_http_headers={"Authorization": f"Bearer {auth_token}"})
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(error.name or "PageError"))
            page.set_default_timeout(60_000)
            response = page.goto(server_url, timeout=120_000)
            assert response is not None and response.ok
            assert "script-src 'self'" in response.headers["content-security-policy"]
            assert page.evaluate("typeof window.AudioContext") == "undefined"
            page.get_by_role("button", name="Audio Generator", exact=True).click()
            form = page.locator("#audio-binaural")
            form.get_by_label("Amplitude").press("Home")
            form.get_by_label("Duration (s)").fill("0.2")
            with page.expect_response("**/audio/binaural") as generated:
                form.get_by_role("button", name="Generate").click()
            assert generated.value.status in (200, 202)
            player = page.get_by_role("group", name="Generated audio")
            status = player.locator("#audio-status")
            expect(status).to_have_text("Ready", timeout=60_000)
            player.get_by_role("button", name="Play", exact=True).press("Enter")
            expect(status).to_have_text("Playback unavailable. Download the WAV instead.")
            expect(player.get_by_role("button", name="Stop")).to_be_disabled()
            expect(player.get_by_label("Position (s)", exact=True)).to_have_value("0")
            with page.expect_download() as saved:
                page.get_by_role("link", name="Download WAV", exact=True).click()
            assert saved.value.suggested_filename.startswith("fluctara_binaural_")
            with wave.open(str(saved.value.path()), "rb") as audio:
                count = audio.getnframes()
                assert count == audio.getframerate() // 5
                samples = audio.readframes(count)
                assert len(samples) == count * audio.getnchannels() * audio.getsampwidth()
                assert not any(samples)
            assert not errors
        finally:
            browser.close()
