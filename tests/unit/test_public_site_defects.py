# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public static site regression tests
"""Verify public static site defects, numerical BT.1702-3 bounds, and gate invariants."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from tools.public_site_gate import (
    SiteParser,
    pages_missing_from_footer,
    parse_csp_policy,
    validate_page_basics,
)
from tools.public_site_shell import PRIMARY_NAVIGATION, footer

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs" / "site"


def _linear_channel(channel: int) -> float:
    u = channel / 255.0
    return u / 12.92 if u <= 0.04045 else ((u + 0.055) / 1.055) ** 2.4


def _luminance(hex_colour: str) -> float:
    r = _linear_channel(int(hex_colour[1:3], 16))
    g = _linear_channel(int(hex_colour[3:5], 16))
    b = _linear_channel(int(hex_colour[5:7], 16))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(fg: str, bg: str) -> float:
    l1, l2 = _luminance(fg), _luminance(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def test_every_public_html_page_has_clean_landmarks_csp_and_no_raw_markdown() -> None:
    """Every shipped HTML page passes strict landmark, CSP3, and Markdown-free invariants."""
    html_files = sorted(p for p in SITE.rglob("*.html") if not p.name.startswith("google"))
    assert len(html_files) >= 20
    for path in html_files:
        text = path.read_text(encoding="utf-8")
        parser = SiteParser()
        parser.feed(text)
        rel = path.relative_to(SITE).as_posix()
        errors = validate_page_basics(rel, parser)
        assert errors == [], f"{rel}: {errors}"
        if path.name in {"terms.html", "privacy-policy.html"}:
            assert "css/legal.css" in text
            assert "js/boot.js" in text
            assert "<style" not in text
            assert "style=" not in text


def test_public_site_css_and_tokens_cover_footer_and_320px_preview_wrapping() -> None:
    """Footer grid handles 5 columns, tokens are defined, and preview buttons wrap cleanly."""
    main_css = (SITE / "css/main.css").read_text(encoding="utf-8")
    landing_css = (SITE / "css/landing.css").read_text(encoding="utf-8")
    preview_css = (SITE / "css/preview.css").read_text(encoding="utf-8")
    assert "--radius-lg:" in main_css
    assert "--border-light:" in main_css
    assert "repeat(4, minmax(0, 1fr))" in main_css
    assert "repeat(4, minmax(0, 1fr))" in landing_css
    assert "max-width: 100%" in preview_css
    assert "white-space: normal" in preview_css
    favicon = (SITE / "assets/favicon.svg").read_text(encoding="utf-8")
    assert "#05090b" in favicon and "#54dcee" in favicon


def test_public_site_gate_rejects_malformed_landmarks_and_ambiguous_csp() -> None:
    """Gate rejects swapped/nested/unclosed <main>, duplicate CSP metas, and directive shadowing."""
    valid_csp = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "media-src 'self' https://app.fluctara.com; connect-src 'none'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; upgrade-insecure-requests"
    )
    base = (
        f'<html><head><meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
        "</head><body><main><p>Clean prose.</p></main></body></html>"
    )
    ok_parser = SiteParser()
    ok_parser.feed(base)
    assert validate_page_basics("ok.html", ok_parser) == []

    # Swapped </main><main> has open=1, close=1 but invalid structure.
    swapped = SiteParser()
    swapped.feed(base.replace("<main><p>Clean prose.</p></main>", "</main><p>Bad</p><main>"))
    swapped_errors = validate_page_basics("swapped.html", swapped)
    assert any("stray closing </main>" in e for e in swapped_errors)
    assert any("unclosed <main>" in e for e in swapped_errors)

    # Nested <main> is rejected.
    nested = SiteParser()
    nested.feed(base.replace("<main>", "<main><main>").replace("</main>", "</main></main>"))
    assert any("nested <main>" in e for e in validate_page_basics("nested.html", nested))

    # Multiple CSP meta declarations are rejected as ambiguous.
    dup_meta = SiteParser()
    dup_meta.feed(
        base.replace(
            "</head>",
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}"></head>',
        )
    )
    assert any("multiple CSP" in e for e in validate_page_basics("dupmeta.html", dup_meta))

    # Duplicate directive shadowing (unsafe-inline first, 'self' second) is rejected per W3C CSP3.
    shadow_csp = f"script-src 'unsafe-inline'; {valid_csp}"
    effective, issues = parse_csp_policy(shadow_csp)
    assert effective["script-src"] == ("'unsafe-inline'",)
    assert any("duplicate CSP directive 'script-src'" in i for i in issues)
    shadow_parser = SiteParser()
    shadow_parser.feed(base.replace(valid_csp, shadow_csp))
    shadow_errors = validate_page_basics("shadow.html", shadow_parser)
    assert any("duplicate CSP directive" in e for e in shadow_errors)
    assert any("unsafe source" in e for e in shadow_errors)

    # Raw ** Markdown markers in visible text are rejected.
    md_parser = SiteParser()
    md_parser.feed(base.replace("Clean prose.", "**Raw bold** prose."))
    assert any("Markdown **" in e for e in validate_page_basics("md.html", md_parser))


def test_main_js_fast_reentry_and_pagehide_close_every_audio_context() -> None:
    """Fast Start-Stop-Start-Stop during fade and mid-fade pagehide leave 0 running contexts."""
    node = shutil.which("node")
    assert node is not None, "node is required to execute the shipped site scripts"
    script = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[1], "utf8");
const timers = new Map();
let nextTimerId = 1;
const listeners = {};
const contexts = [];
let oscStops = 0;

function makeEl(id) {
  const handlers = {};
  return {
    id, textContent: "", value: "0.75", offsetWidth: 320, offsetHeight: 160,
    style: {}, classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    addEventListener(ev, fn) { (handlers[ev] = handlers[ev] || []).push(fn); },
    click() { (handlers.click || []).forEach((fn) => fn()); },
    setAttribute() {}, getAttribute() { return ""; },
    getContext() {
      return {
        clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
        setTransform() {}, createLinearGradient() { return { addColorStop() {} }; },
        arc() {}, fill() {}, fillRect() {},
      };
    },
  };
}
const els = {
  "coherence-slider": makeEl("coherence-slider"),
  "demo-canvas": makeEl("demo-canvas"),
  "coherence-val": makeEl("coherence-val"),
  "demo-r": makeEl("demo-r"),
  "demo-freq": makeEl("demo-freq"),
  "demo-sep": makeEl("demo-sep"),
  "demo-audio-btn": makeEl("demo-audio-btn"),
  "welcome": makeEl("welcome"),
};
class FakeAudioContext {
  constructor() {
    this.currentTime = 0;
    this.state = "running";
    this.destination = {};
    contexts.push(this);
  }
  resume() {}
  close() { this.state = "closed"; }
  createChannelMerger() { return { connect(n) { return n; } }; }
  createGain() {
    return {
      gain: {
        value: 0.12, cancelScheduledValues() {}, setValueAtTime() {},
        linearRampToValueAtTime() {}, setTargetAtTime() {},
      },
      connect(n) { return n; },
    };
  }
  createOscillator() {
    return {
      frequency: { value: 0, setTargetAtTime() {} },
      type: "sine", connect() {}, start() {}, stop() { oscStops++; },
    };
  }
}
const sandbox = {
  window: {
    matchMedia() { return { matches: true, addEventListener() {} }; },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    AudioContext: FakeAudioContext,
    devicePixelRatio: 1, innerHeight: 800, scrollY: 0, location: { hash: "" },
  },
  document: {
    documentElement: { getAttribute() { return "dark"; }, setAttribute() {}, scrollHeight: 1000 },
    getElementById(id) { return els[id] || null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    addEventListener() {},
    hidden: false,
  },
  localStorage: { getItem() { return null; }, setItem() {} },
  IntersectionObserver: class { observe() {} },
  requestAnimationFrame() { return 1; },
  cancelAnimationFrame() {},
  setTimeout(fn) { const id = nextTimerId++; timers.set(id, fn); return id; },
  clearTimeout(id) { timers.delete(id); },
  Math, Date, console,
};
sandbox.self = sandbox.window;
vm.runInNewContext(code, sandbox);

// 1. Fast Start -> Stop -> Start (before 180 ms fade finishes!) -> Stop -> flush timers.
els["demo-audio-btn"].click();
els["demo-audio-btn"].click();
els["demo-audio-btn"].click();
els["demo-audio-btn"].click();
for (const [id, fn] of [...timers.entries()]) { timers.delete(id); fn(); }
const afterFastReentryRunning = contexts.filter((c) => c.state !== "closed").length;

// 2. Start -> Stop (mid-fade) -> Start -> pagehide (both fading and active must close at once).
els["demo-audio-btn"].click();
els["demo-audio-btn"].click();
els["demo-audio-btn"].click();
(listeners.pagehide || []).forEach((fn) => fn());
const afterPagehideRunning = contexts.filter((c) => c.state !== "closed").length;

console.log(JSON.stringify({
  totalCreated: contexts.length,
  afterFastReentryRunning,
  afterPagehideRunning,
  oscStops,
  pendingTimers: timers.size,
}));
"""
    res = subprocess.run(
        [node, "-e", script, str(SITE / "js/main.js")],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(res.stdout.strip())
    assert data == {
        "totalCreated": 4,
        "afterFastReentryRunning": 0,
        "afterPagehideRunning": 0,
        "oscStops": 8,
        "pendingTimers": 0,
    }, data


def test_preview_js_entrainment_safety_unavailable_media_and_single_raf_owner() -> None:
    """Execute shipped preview.js across all 8 profiles, media failure, and visibility cycles."""
    node = shutil.which("node")
    assert node is not None, "node is required to execute the shipped site scripts"
    script = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[1], "utf8");

let nowMs = 10000;
class FakeDate extends Date { static now() { return nowMs; } }

const rafQueue = new Map();
let nextRaf = 1;
const timeoutQueue = new Map();
let nextTimeout = 1;
const docHandlers = {};
let oscCreated = 0;
const fillDraws = [];

function makeBtn(attrs = {}) {
  const handlers = {};
  return {
    attrs: { ...attrs }, hidden: false, disabled: false, checked: false, textContent: "",
    addEventListener(ev, fn) { (handlers[ev] = handlers[ev] || []).push(fn); },
    dispatch(ev) { (handlers[ev] || []).forEach((fn) => fn({ preventDefault() {} })); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    removeAttribute(k) { delete this.attrs[k]; },
    focus() {},
  };
}

const profiles = [
  "delta_sleep", "theta_meditation", "safe_mode", "color_therapy",
  "alpha_relaxation", "bilateral_hemisync", "beta_focus", "gamma_genus_40hz",
];
const armBtns = profiles.map((p) => makeBtn({ "data-preview-profile": p }));
const modeBtns = ["lissajous", "chladni", "entrainment"].map((m) =>
  makeBtn({ "data-preview-mode": m })
);
const trigger = makeBtn({
  "data-preview-src": "https://app.fluctara.com/media/preview/528hz.mp3",
  "data-preview-title": "528 Hz — 30-second excerpt",
  "data-preview-meta": "Carrier 528 Hz",
  "data-preview-beat-hz": "10",
});
const closeBtn = makeBtn();
const stopBtn = makeBtn();
const consentBox = makeBtn();
const armPanel = makeBtn();
const armWarning = makeBtn();
const titleEl = makeBtn();
const metaEl = makeBtn();
const kindEl = makeBtn();

const audioHandlers = {};
const audioEl = {
  attrs: {}, paused: true, src: "",
  addEventListener(ev, fn) { (audioHandlers[ev] = audioHandlers[ev] || []).push(fn); },
  dispatch(ev) { (audioHandlers[ev] || []).forEach((fn) => fn()); },
  getAttribute(k) { return k === "src" ? (this.src || null) : (this.attrs[k] ?? null); },
  removeAttribute(k) { if (k === "src") this.src = ""; delete this.attrs[k]; },
  play() { this.paused = false; return Promise.resolve(); },
  pause() { this.paused = true; },
  load() {},
};

const canvasCtx = {
  fillStyle: "",
  clearRect() {}, setTransform() {}, save() {}, restore() {},
  beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
  createImageData(w, h) { return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }; },
  putImageData() {}, drawImage() {},
  fillRect(x, y, w, h) { fillDraws.push({ style: this.fillStyle, x, y, w, h, t: nowMs }); },
};
const canvasEl = {
  width: 640, height: 360, offsetWidth: 640, offsetHeight: 360,
  getContext() { return canvasCtx; },
};

const dialog = {
  open: false,
  showModal() { this.open = true; },
  close() { this.open = false; },
  addEventListener() {},
  querySelector(sel) {
    const map = {
      audio: audioEl, canvas: canvasEl,
      "[data-preview-close]": closeBtn, "[data-preview-title]": titleEl,
      "[data-preview-meta]": metaEl, "[data-preview-kind]": kindEl,
      "[data-preview-arm]": armPanel, "[data-preview-arm-warning]": armWarning,
      "[data-preview-stop]": stopBtn, "[data-preview-consent]": consentBox,
    };
    return map[sel] || null;
  },
  querySelectorAll(sel) {
    if (sel === "[data-preview-mode]") return modeBtns;
    if (sel === "[data-preview-profile]") return armBtns;
    return [];
  },
};

class FakeAudioCtx {
  constructor() { this.state = "running"; this.currentTime = 0; this.destination = {}; }
  resume() {}
  createMediaElementSource() { return { connect() {} }; }
  createChannelSplitter() { return { connect() {} }; }
  createAnalyser() {
    return {
      fftSize: 2048, frequencyBinCount: 1024, connect() {},
      getFloatTimeDomainData(a) { a.fill(0); }, getByteFrequencyData(a) { a.fill(0); },
    };
  }
  createOscillator() {
    oscCreated++;
    return { frequency: { value: 0 }, connect() {}, start() {}, stop() {} };
  }
}

const byId = {
  "preview-dialog": dialog,
  "preview-audio": audioEl,
  "preview-canvas": canvasEl,
  "preview-title": titleEl,
  "preview-meta": metaEl,
  "preview-close": closeBtn,
  "preview-kind": kindEl,
  "preview-arm": armPanel,
  "preview-arm-warning": armWarning,
  "preview-stop": stopBtn,
  "preview-consent": consentBox,
  "preview-stage": makeBtn(),
  "preview-fullscreen": makeBtn(),
};
const doc = {
  hidden: false, visibilityState: "visible",
  documentElement: {},
  getElementById(id) { return byId[id] || null; },
  querySelectorAll(sel) { return sel === "[data-preview-src]" ? [trigger] : []; },
  createElement() { return { width: 10, height: 10, getContext() { return canvasCtx; } }; },
  addEventListener(ev, fn) { (docHandlers[ev] = docHandlers[ev] || []).push(fn); },
};
const win = {
  matchMedia() { return { matches: false, addEventListener() {} }; },
  addEventListener() {},
  AudioContext: FakeAudioCtx,
  devicePixelRatio: 1,
  requestAnimationFrame(fn) { const id = nextRaf++; rafQueue.set(id, fn); return id; },
  cancelAnimationFrame(id) { rafQueue.delete(id); },
  setTimeout(fn) { const id = nextTimeout++; timeoutQueue.set(id, fn); return id; },
  clearTimeout(id) { timeoutQueue.delete(id); },
};
const sandbox = {
  window: win, document: doc, self: win,
  getComputedStyle() { return { getPropertyValue() { return "#54dcee"; } }; },
  Float32Array, Uint8Array, Uint8ClampedArray, Math, Date: FakeDate, console,
};
vm.runInNewContext(code, sandbox);

function stepRaf() {
  const entries = [...rafQueue.entries()];
  rafQueue.clear();
  for (const [, fn] of entries) fn();
  return entries.length;
}

// 1. Open dialog and test unavailable media host: zero oscillators, honest unavailable label.
trigger.dispatch("click");
audioEl.dispatch("error");
const unavailableCheck = {
  oscCreated,
  paused: audioEl.paused,
  meta: metaEl.textContent,
  kind: kindEl.textContent,
  pendingRafAfterError: rafQueue.size,
};

// 2. Test single RAF owner across visibility hide -> restore -> reopen.
closeBtn.dispatch("click");
trigger.dispatch("click");
const rafBeforeHide = rafQueue.size;
doc.hidden = true; doc.visibilityState = "hidden";
(docHandlers.visibilitychange || []).forEach((fn) => fn());
const rafWhileHidden = rafQueue.size;
doc.hidden = false; doc.visibilityState = "visible";
(docHandlers.visibilitychange || []).forEach((fn) => fn());
const rafAfterRestore = rafQueue.size;

// 3. Test numerical BT.1702-3 output across ALL 8 profiles (including spectrum at 24 hue steps).
const profileMetrics = {};
for (let pi = 0; pi < profiles.length; pi++) {
  modeBtns[2].dispatch("click"); // entrainment
  consentBox.checked = true;
  armBtns[pi].dispatch("click");
  fillDraws.length = 0;
  const startMs = nowMs;
  // Sweep 0..3 s at 20 fps for rate check, then 3.5..12 s to cover full 12-second spectrum cycle.
  for (let step = 0; step < 60; step++) {
    nowMs = startMs + step * 50;
    stepRaf();
  }
  for (let step = 7; step <= 24; step++) {
    nowMs = startMs + step * 500;
    stepRaf();
  }
  profileMetrics[profiles[pi]] = fillDraws.slice();
}

console.log(JSON.stringify({
  unavailableCheck,
  rafOwnership: { rafBeforeHide, rafWhileHidden, rafAfterRestore },
  profileMetrics,
}));
"""
    res = subprocess.run(
        [node, "-e", script, str(SITE / "js/preview.js")],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(res.stdout.strip())
    unavail = data["unavailableCheck"]
    assert unavail["oscCreated"] == 0, "Media error must never start hidden oscillators"
    assert unavail["paused"] is True
    assert "unavailable" in unavail["meta"].lower()
    assert "unavailable" in unavail["kind"].lower()
    assert unavail["pendingRafAfterError"] == 0

    assert data["rafOwnership"] == {
        "rafBeforeHide": 1,
        "rafWhileHidden": 0,
        "rafAfterRestore": 1,
    }

    canvas_area = 640 * 360
    rgba_re = re.compile(r"^rgba\((\d+),(\d+),(\d+),([0-9.]+)\)$")
    for profile_name, draws in data["profileMetrics"].items():
        assert len(draws) >= 60, f"{profile_name} produced too few draws"
        alphas_first_sec: list[float] = []
        t0 = draws[0]["t"]
        for d in draws:
            area_frac = (d["w"] * d["h"]) / canvas_area
            assert area_frac <= 0.25, f"{profile_name}: area {area_frac:.3f} > 0.25"
            m = rgba_re.match(d["style"])
            assert m is not None, f"{profile_name}: unexpected fillStyle {d['style']!r}"
            r, g, b = (_linear_channel(int(m.group(i))) for i in (1, 2, 3))
            alpha = float(m.group(4))
            assert alpha <= 0.451, f"{profile_name}: alpha {alpha} > 0.45"
            if r + g + b > 0:
                ratio = r / (r + g + b)
                assert ratio < 0.75, f"{profile_name}: linear red ratio {ratio:.4f} >= 0.75"
            if d["t"] - t0 <= 1000:
                alphas_first_sec.append(alpha)
        # Count rising transitions (flashes) in the first 1-second window: must be <= 3 (BT.1702-3).
        rises = sum(
            1
            for i in range(1, len(alphas_first_sec))
            if alphas_first_sec[i] > alphas_first_sec[i - 1] + 0.05
            and (i == 1 or alphas_first_sec[i - 1] <= alphas_first_sec[i - 2])
        )
        assert rises <= 3, f"{profile_name}: {rises} rises/s exceeds ITU-R BT.1702-3 3 Hz ceiling"


def test_public_site_gate_rejects_csp_outside_head_or_after_resources() -> None:
    """Gate rejects CSP meta outside direct <head> parent or after head scripts/stylesheets."""
    valid_csp = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "media-src 'self' https://app.fluctara.com; connect-src 'none'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; upgrade-insecure-requests"
    )
    in_body = (
        "<html><head></head><body>"
        f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
        "<main><p>Body CSP is ignored by browsers.</p></main></body></html>"
    )
    body_parser = SiteParser()
    body_parser.feed(in_body)
    body_errors = validate_page_basics("body-csp.html", body_parser)
    assert any("effective <head>" in e for e in body_errors)

    after_script = (
        '<html><head><script src="/js/boot.js"></script>'
        f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
        "</head><body><main><p>Late CSP misses earlier script.</p></main></body></html>"
    )
    late_parser = SiteParser()
    late_parser.feed(after_script)
    late_errors = validate_page_basics("late-csp.html", late_parser)
    assert any("must precede protected head resources" in e for e in late_errors)


def test_consent_disclosure_matches_effective_sub3hz_rates_and_bounded_aperture() -> None:
    """Every shipped preview consent panel accurately discloses effective preview rate and area."""
    preview_js = (SITE / "js/preview.js").read_text(encoding="utf-8")
    assert "full field of colour" not in preview_js
    assert "44% by 44% aperture" in preview_js
    assert "photosensitive" in preview_js

    expected_rates = {
        "delta_sleep": "2 Hz preview",
        "theta_meditation": "1.5 Hz preview",
        "safe_mode": "1.5 Hz preview",
        "color_therapy": "2 Hz preview",
        "alpha_relaxation": "2.5 Hz preview",
        "bilateral_hemisync": "2.5 Hz preview",
        "beta_focus": "1.75 Hz preview",
        "gamma_genus_40hz": "2.5 Hz preview",
    }
    checked = 0
    for html_path in sorted(SITE.rglob("*.html")):
        text = html_path.read_text(encoding="utf-8")
        if "data-preview-profile=" not in text:
            continue
        checked += 1
        for profile, expected_rate in expected_rates.items():
            pattern = rf'data-preview-profile="{profile}">([^<]+)</button>'
            m = re.search(pattern, text)
            assert m is not None, f"{html_path}: missing button for {profile}"
            assert expected_rate in m.group(1), (
                f"{html_path}: {profile} button {m.group(1)!r} missing {expected_rate!r}"
            )
    assert checked == 17


def test_public_site_gate_rejects_html5_implicitly_closed_or_nested_head_csp() -> None:
    """Malformed <head> preludes that implicitly enter <body> or nest CSP fail validation."""
    valid_csp = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "media-src 'self' https://app.fluctara.com; connect-src 'none'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; upgrade-insecure-requests"
    )
    # 1. Non-metadata tag inside <head> implicitly closes <head> per HTML5 §13.2.6.4.4.
    div_in_head = (
        "<html><head><div class='banner'></div>"
        f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
        "</head><body><main><p>Malformed head.</p></main></body></html>"
    )
    p1 = SiteParser()
    p1.feed(div_in_head)
    e1 = validate_page_basics("div-in-head.html", p1)
    assert any("effective <head>" in e for e in e1)

    # 2. Non-whitespace text directly inside <head> implicitly closes <head> per HTML5.
    text_in_head = (
        "<html><head>stray text"
        f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
        "</head><body><main><p>Stray head text.</p></main></body></html>"
    )
    p2 = SiteParser()
    p2.feed(text_in_head)
    e2 = validate_page_basics("text-in-head.html", p2)
    assert any("effective <head>" in e for e in e2)

    # 3. CSP nested inside <noscript> or <template> is not an effective direct <head> CSP.
    noscript_csp = (
        "<html><head><noscript>"
        f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
        "</noscript></head><body><main><p>Nested CSP.</p></main></body></html>"
    )
    p3 = SiteParser()
    p3.feed(noscript_csp)
    e3 = validate_page_basics("noscript-csp.html", p3)
    assert any("effective <head>" in e for e in e3)

    # 4. Valid metadata prelude (<title> text does NOT implicitly close <head>).
    valid_head = (
        '<html><head><meta charset="utf-8"><title>Fluctara</title>'
        f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
        "</head><body><main><p>Valid head.</p></main></body></html>"
    )
    p4 = SiteParser()
    p4.feed(valid_head)
    e4 = validate_page_basics("valid-head.html", p4)
    assert not any("CSP" in e or "<head>" in e for e in e4)

    # 5. Bilateral consent copy states the full-canvas denominator explicitly.
    preview_js = (SITE / "js/preview.js").read_text(encoding="utf-8")
    assert "under 10% of the full canvas per side in Bilateral" in preview_js


def test_public_site_gate_rejects_malformed_document_prelude_before_head() -> None:
    """Gate rejects content before <html> or between <html> and <head> per HTML5 prelude rules."""
    valid_csp = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "media-src 'self' https://app.fluctara.com; connect-src 'none'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; upgrade-insecure-requests"
    )
    malformed_cases = [
        (
            "div-before-html.html",
            "<div></div><html><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>Body before html.</p></main></body></html>",
        ),
        (
            "text-before-html.html",
            "stray text<html><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>Text before html.</p></main></body></html>",
        ),
        (
            "tag-before-head.html",
            "<html><p>early</p><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>Tag before head.</p></main></body></html>",
        ),
        (
            "text-before-head.html",
            "<html>stray text<head>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>Text before head.</p></main></body></html>",
        ),
        (
            "meta-before-head.html",
            '<html><meta charset="utf-8"><head>'
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>Implicit head before literal head.</p></main></body></html>",
        ),
    ]
    for name, markup in malformed_cases:
        parser = SiteParser()
        parser.feed(markup)
        errors = validate_page_basics(name, parser)
        assert any("malformed document prelude" in e or "effective <head>" in e for e in errors), (
            f"{name} should fail prelude/head validation, got {errors}"
        )

    # Positive control: DOCTYPE + comments + whitespace before <html> and <head> are valid.
    valid_doc = (
        "<!DOCTYPE html>\n<!-- header comment -->\n"
        '<html lang="en-GB">\n  <!-- head comment -->\n  <head>\n'
        '    <meta charset="utf-8">\n'
        f'    <meta http-equiv="Content-Security-Policy" content="{valid_csp}">\n'
        "  </head>\n  <body><main><p>Valid prelude.</p></main></body>\n</html>"
    )
    ok_parser = SiteParser()
    ok_parser.feed(valid_doc)
    ok_errors = validate_page_basics("valid-prelude.html", ok_parser)
    assert not any("CSP" in e or "<head>" in e or "prelude" in e for e in ok_errors)


def test_public_site_gate_enforces_html5_ascii_whitespace_and_endtag_prelude_rules() -> None:
    """Unicode non-ASCII whitespace and stray end tags fail effective-head checks."""
    valid_csp = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "media-src 'self' https://app.fluctara.com; connect-src 'none'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; upgrade-insecure-requests"
    )
    tricky_cases = [
        (
            "nbsp-before-head.html",
            "<html>\u00a0<head>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>NBSP before head.</p></main></body></html>",
        ),
        (
            "entity-nbsp-in-head.html",
            "<html><head>&nbsp;"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>Entity NBSP inside head.</p></main></body></html>",
        ),
        (
            "emspace-before-html.html",
            "\u2003<html><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>Em-space before html.</p></main></body></html>",
        ),
        (
            "end-body-before-head.html",
            "<html></body><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>End body before head.</p></main></body></html>",
        ),
        (
            "end-head-before-html.html",
            "</head><html><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>End head before html.</p></main></body></html>",
        ),
        (
            "end-br-in-head.html",
            "<html><head></br>"
            f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
            "</head><body><main><p>End br inside head.</p></main></body></html>",
        ),
    ]
    for name, markup in tricky_cases:
        parser = SiteParser()
        parser.feed(markup)
        errors = validate_page_basics(name, parser)
        assert any("malformed document prelude" in e or "effective <head>" in e for e in errors), (
            f"{name} should fail strict HTML5 prelude/head validation, got {errors}"
        )


def test_public_site_gate_enforces_first_attribute_wins_and_rejects_duplicate_attributes() -> None:
    """Duplicate HTML attributes use HTML5 first-wins semantics and fail closed."""
    valid_csp = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "media-src 'self' https://app.fluctara.com; connect-src 'none'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; upgrade-insecure-requests"
    )
    dup_csp_html = (
        '<!DOCTYPE html><html lang="en-GB"><head>'
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'unsafe-inline'\" "
        f'content="{valid_csp}">'
        "</head><body><main><h1>Dup</h1><p>Duplicate CSP attr.</p></main></body></html>"
    )
    parser = SiteParser()
    parser.feed(dup_csp_html)
    # HTML5 §13.2.5.33 first-attribute-wins means the unsafe first content attribute is observed.
    assert parser.csp == "default-src 'unsafe-inline'"
    assert ("meta", "content") in parser.duplicate_attributes
    errors = validate_page_basics("dup-csp.html", parser)
    assert any("duplicate HTML attributes" in e for e in errors), errors

    dup_resource_html = (
        '<!DOCTYPE html><html lang="en-GB"><head>'
        f'<meta http-equiv="Content-Security-Policy" content="{valid_csp}">'
        '<script src="https://evil.example/a.js" src="js/main.js"></script>'
        "</head><body><main><h1>Dup</h1><p>Duplicate script src attribute.</p></main></body></html>"
    )
    parser2 = SiteParser()
    parser2.feed(dup_resource_html)
    assert parser2.resources == ["https://evil.example/a.js"]
    assert ("script", "src") in parser2.duplicate_attributes
    errors2 = validate_page_basics("dup-script.html", parser2)
    assert any("duplicate HTML attributes" in e for e in errors2), errors2


def test_footer_bottom_meets_wcag_aa_contrast_in_both_themes() -> None:
    """Shared footer-bottom text keeps >= 4.5:1 WCAG AA contrast in dark and light themes."""
    main_css = (SITE / "css/main.css").read_text(encoding="utf-8")
    blocks = re.findall(r"\.footer-bottom\s*\{([^}]*)\}", main_css)
    assert blocks, "expected .footer-bottom rules in main.css"
    for block in blocks:
        assert "opacity:" not in block, f".footer-bottom must not dim text below WCAG AA: {block}"

    dark_root = re.search(r":root\s*\{([^}]*)\}", main_css)
    light_root = re.search(r':root\[data-theme="light"\]\s*\{([^}]*)\}', main_css)
    assert dark_root is not None and light_root is not None
    for label, block in (("dark", dark_root.group(1)), ("light", light_root.group(1))):
        fg_m = re.search(r"--text-secondary:\s*(#[0-9a-fA-F]{6})", block)
        bg_m = re.search(r"--bg-primary:\s*(#[0-9a-fA-F]{6})", block)
        assert fg_m is not None and bg_m is not None, label
        ratio = _contrast(fg_m.group(1), bg_m.group(1))
        assert ratio >= 4.5, f"{label} footer contrast {ratio:.2f}:1 < 4.5:1"


def test_links_without_their_own_style_take_the_palette_and_stay_readable() -> None:
    """A link in running text has a palette colour with >= 4.5:1 on every page background."""
    main_css = (SITE / "css/main.css").read_text(encoding="utf-8")
    themes = (
        re.search(r"^:root \{(.*?)^\}", main_css, re.M | re.S),
        re.search(r'^:root\[data-theme="light"\] \{(.*?)^\}', main_css, re.M | re.S),
    )

    for state in ("a", "a:hover"):
        rule = re.search(rf"^:where\({state}\) \{{ color: var\((--[a-z-]+)\);", main_css, re.M)
        assert rule, f"no weightless rule for {state}"
        for theme in themes:
            assert theme
            tokens = dict(re.findall(r"(--[a-z-]+): (#[0-9a-f]{6});", theme.group(1)))
            for background in ("--bg-primary", "--bg-secondary", "--bg-card"):
                ratio = _contrast(tokens[rule.group(1)], tokens[background])
                assert ratio >= 4.5, f"{state} on {background}: {ratio:.2f}:1"


def test_the_footer_links_every_published_page_or_the_page_above_it() -> None:
    """A page of the sitemap that the footer omits is named, and none is omitted now."""
    sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    links = footer(0).split('<div class="footer-bottom"')[0]
    assert pages_missing_from_footer(sitemap, links) == []

    atlas = '<a href="/human-holonomic-atlas/">Human Holonomic Atlas</a>'
    assert atlas in links
    missing = pages_missing_from_footer(sitemap, links.replace(atlas, ""))
    assert "/human-holonomic-atlas/" in missing
    assert "/human-holonomic-atlas/body.html" in missing
    assert all(route.startswith("/human-holonomic-atlas/") for route in missing)
    assert ("/human-holonomic-atlas/", "Atlas") in PRIMARY_NAVIGATION


def test_topic_breadcrumbs_and_sensory_anchor_scroll_clearance_css() -> None:
    """Topic breadcrumbs drop duplicate side padding and sensory targets clear sticky jump bar."""
    topic_css = (SITE / "css/topic.css").read_text(encoding="utf-8")
    assert ".container > .breadcrumbs" in topic_css
    assert "padding-inline: 0" in topic_css
    assert len(topic_css.encode("utf-8")) <= 20_000

    sensory_css = (SITE / "css/sensory.css").read_text(encoding="utf-8")
    sensory_crumbs = re.search(r"\.sensory-main\s+\.breadcrumbs\s*\{([^}]*)\}", sensory_css)
    assert sensory_crumbs is not None
    assert "max-width: none" in sensory_crumbs.group(1)
    assert "margin-inline: 0" in sensory_crumbs.group(1)
    # The page already reserves the global header. Only add the sticky section bar.
    main_css = (SITE / "css/main.css").read_text(encoding="utf-8")
    assert re.search(r"html\s*\{[^}]*scroll-padding-top:\s*var\(--nav-height\)", main_css)
    anchors = re.search(
        r"(#body-atlas,[^{}]+)\s*\{\s*scroll-margin-top:\s*var\(--jump-offset\);\s*\}",
        sensory_css,
    )
    assert anchors is not None
    assert {item.strip() for item in anchors.group(1).split(",")} >= {
        "#body-atlas",
        "#loop-list",
        "#regional-zoom-drawer",
        "#anatomy-reference",
        "#compatibility",
        "#device-guide",
        "#device-directory",
        "#for-researchers",
        "#ecosystem-explorer",
        "#table-heading",
    }
    assert re.search(r"\.sensory-main\s*\{[^}]*--jump-offset: 52px;", sensory_css)
    for width, offset in ((640, 54), (500, 98)):
        media = f"@media (max-width: {width}px)"
        assert (
            f".sensory-main {{ --jump-offset: {offset}px; }}"
            in sensory_css.split(media, 1)[1].split("@media", 1)[0]
        )

    eco_js = (SITE / "js/sensory-ecosystem.js").read_text(encoding="utf-8")
    assert "sensory-jump-bar" in eco_js
    assert 'a[href="#ecosystem-explorer"]' in eco_js

    guide_js = (SITE / "js/sensory-guide.js").read_text(encoding="utf-8")
    assert "resolveLoopId" in guide_js
    assert "window.location.hash" in guide_js
    assert 'a[href^="#"]' in guide_js
