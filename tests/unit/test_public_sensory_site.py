# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public sensory body map tests
"""Verify strict-CSP compliance, 100% generator branches, catalogue honesty, and reduced motion."""

from __future__ import annotations

import copy
import json
import re
import runpy
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from tools.public_sensory_content import (
    INTERFACE_SPECS,
    MarkerPlacement,
    RuntimeDeviceEntry,
)
from tools.public_sensory_site import (
    CANONICAL_URL,
    HTML_BYTE_BUDGET,
    SensorySiteError,
    _assert_refused,
    _project_interface,
    _resolve_interface_status,
    build_snapshot,
    check,
    main,
    project_integration_status,
    render_html,
    self_test,
    validate_rendered_html,
    validate_snapshot,
)
from tools.public_site_gate import (
    STALE_OR_UNSAFE_COPY,
    SiteParser,
    parse_csp_policy,
    validate_page_basics,
    validate_strict_page,
)
from tools.public_site_shell import FOOTER_MAP, PRIMARY_NAVIGATION

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus
from fluctara.visualization.vocabulary import FIGURE_NAMES

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs" / "site"
SENSORY_HTML = SITE / "sensory" / "index.html"
SENSORY_CSS = SITE / "css" / "sensory.css"
SENSORY_DATA_JS = SITE / "js" / "sensory-data.js"
SENSORY_MAP_JS = SITE / "js" / "sensory-map.js"


def _load_snapshot_from_js() -> dict[str, object]:
    """Extract and parse ``window.FLUCTARA_BODY_MAP`` directly from the shipped JS file."""

    source = SENSORY_DATA_JS.read_text(encoding="utf-8")
    match = re.search(
        r"window\.FLUCTARA_BODY_MAP\s*=\s*Object\.freeze\((\{.*\})\);",
        source,
        flags=re.DOTALL,
    )
    assert match is not None, "sensory-data.js must assign window.FLUCTARA_BODY_MAP"
    payload = json.loads(match.group(1).replace(r"<\/", "</"))
    assert isinstance(payload, dict)
    return payload


def _clone_snapshot() -> dict[str, Any]:
    """Return a deep mutable copy of the canonical snapshot for negative-control mutations."""

    return copy.deepcopy(build_snapshot())


def test_generated_sensory_page_and_data_match_catalog_freshness() -> None:
    """Committed HTML and JS stay byte-identical to ``tools/public_sensory_site.py``."""

    assert check(SITE) == []
    assert self_test() == 5


def test_every_catalog_device_is_projected_verbatim_without_status_inflation() -> None:
    """Every ``DEVICE_CATALOG`` entry keeps its verbatim ``IntegrationStatus`` with no promotion."""

    snapshot = _load_snapshot_from_js()
    catalog_devices = snapshot["catalog_devices"]
    assert isinstance(catalog_devices, Mapping)
    assert set(catalog_devices.keys()) == {dt.value for dt in DEVICE_CATALOG}

    for dt, info in DEVICE_CATALOG.items():
        record = catalog_devices[dt.value]
        assert isinstance(record, Mapping)
        assert record["integration"] == info.integration.value
        expected_tier = project_integration_status(info.integration)
        assert record["public_status"] == expected_tier
        if info.integration is IntegrationStatus.SIMULATED:
            assert record["public_status"] == "simulated"
            assert record["public_status"] != "works_today"
        if info.integration in {
            IntegrationStatus.NOT_INTEGRATED,
            IntegrationStatus.OPERATOR_ACCESS_REQUIRED,
        }:
            assert record["public_status"] == "planned"

    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, Sequence)
    seen_catalog_types: set[str] = set()
    for item in interfaces:
        assert isinstance(item, Mapping)
        devices = item["devices"]
        assert isinstance(devices, Sequence)
        for dev in devices:
            assert isinstance(dev, Mapping)
            if dev.get("source") == "catalog":
                dt_name = str(dev["device_type"])
                seen_catalog_types.add(dt_name)
                cat_info = DEVICE_CATALOG[DeviceType(dt_name)]
                assert dev["integration"] == cat_info.integration.value
                assert dev["public_status"] == project_integration_status(cat_info.integration)
    assert seen_catalog_types == {dt.value for dt in DEVICE_CATALOG}


def test_projection_helpers_cover_all_status_tiers_and_edge_branches() -> None:
    """Projection helpers map every status tier cleanly without inflating simulated sources."""

    assert (
        project_integration_status(IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED)
        == "works_today"
    )
    assert project_integration_status(IntegrationStatus.SIMULATED) == "simulated"
    assert project_integration_status(IntegrationStatus.OPERATOR_ACCESS_REQUIRED) == "planned"
    assert project_integration_status(IntegrationStatus.NOT_INTEGRATED) == "planned"

    assert _resolve_interface_status(["works_today"], [], "planned") == (
        "works_today",
        IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value,
    )
    assert _resolve_interface_status(["simulated"], [], "planned") == (
        "simulated",
        IntegrationStatus.SIMULATED.value,
    )
    assert _resolve_interface_status(["planned"], [], "works_today") == (
        "planned",
        IntegrationStatus.NOT_INTEGRATED.value,
    )
    assert _resolve_interface_status([], [], "simulated") == (
        "simulated",
        IntegrationStatus.SIMULATED.value,
    )

    with pytest.raises(SensorySiteError, match="unknown DeviceType"):
        _project_interface(INTERFACE_SPECS[0], {})

    back_only_simulated = replace(
        INTERFACE_SPECS[0],
        id="sim-back-only",
        views=("back",),
        front=None,
        back=MarkerPlacement(x=230, y=100, lx=350, ly=100, align="start"),
        catalog_devices=(),
        runtime_devices=(
            RuntimeDeviceEntry(
                name="Synthetic Dorsal Driver",
                public_status="simulated",
                integration=IntegrationStatus.SIMULATED.value,
                detail="Simulated runtime path for testing.",
            ),
        ),
    )
    projected = _project_interface(back_only_simulated, DEVICE_CATALOG)
    assert projected["status"] == "simulated"
    assert projected["has_simulated"] is True
    assert projected["pos"] == {
        "back": {"x": 230, "y": 100, "lx": 350, "ly": 100, "align": "start"}
    }


def test_validate_snapshot_refuses_every_malformed_or_inflated_structure() -> None:
    """Every refusal branch in ``validate_snapshot`` rejects a broken snapshot with exact reason."""

    bad_schema = _clone_snapshot()
    bad_schema["schema"] = "fluctara.body-map.v0"
    with pytest.raises(SensorySiteError, match="schema must equal"):
        validate_snapshot(bad_schema)

    bad_vocab_type = _clone_snapshot()
    bad_vocab_type["visual_vocabulary"] = "not-a-mapping"
    with pytest.raises(SensorySiteError, match="visual_vocabulary must be a mapping"):
        validate_snapshot(bad_vocab_type)

    bad_vocab_figures = _clone_snapshot()
    bad_vocab_figures["visual_vocabulary"]["figure_names"] = [*FIGURE_NAMES, "invented"]
    with pytest.raises(SensorySiteError, match="FIGURE_NAMES"):
        validate_snapshot(bad_vocab_figures)

    bad_vocab_brightness = _clone_snapshot()
    bad_vocab_brightness["visual_vocabulary"]["max_brightness"] = 0.99
    with pytest.raises(SensorySiteError, match="MAXIMUM_VISUAL_BRIGHTNESS"):
        validate_snapshot(bad_vocab_brightness)

    bad_cat_type = _clone_snapshot()
    bad_cat_type["catalog_devices"] = []
    with pytest.raises(SensorySiteError, match="catalog_devices must be a mapping"):
        validate_snapshot(bad_cat_type)

    bad_cat_drift = _clone_snapshot()
    del bad_cat_drift["catalog_devices"][DeviceType.APOLLO_NEURO.value]
    with pytest.raises(SensorySiteError, match="catalog_devices drift"):
        validate_snapshot(bad_cat_drift)

    bad_cat_record = _clone_snapshot()
    bad_cat_record["catalog_devices"][DeviceType.APOLLO_NEURO.value] = "broken"
    with pytest.raises(SensorySiteError, match="malformed catalog record"):
        validate_snapshot(bad_cat_record)

    bad_cat_integration = _clone_snapshot()
    bad_cat_integration["catalog_devices"][DeviceType.SYNTHETIC_EEG.value]["integration"] = (
        IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED.value
    )
    with pytest.raises(SensorySiteError, match="differs from catalog"):
        validate_snapshot(bad_cat_integration)

    bad_cat_promotion = _clone_snapshot()
    bad_cat_promotion["catalog_devices"][DeviceType.SYNTHETIC_EEG.value]["public_status"] = (
        "works_today"
    )
    with pytest.raises(SensorySiteError, match="no status inflation"):
        validate_snapshot(bad_cat_promotion)

    bad_ifaces_empty = _clone_snapshot()
    bad_ifaces_empty["interfaces"] = []
    with pytest.raises(SensorySiteError, match="interfaces must be a non-empty sequence"):
        validate_snapshot(bad_ifaces_empty)

    bad_iface_entry = _clone_snapshot()
    bad_iface_entry["interfaces"][0] = "not-a-mapping"
    with pytest.raises(SensorySiteError, match="every interface entry must be a mapping"):
        validate_snapshot(bad_iface_entry)

    bad_iface_dup = _clone_snapshot()
    bad_iface_dup["interfaces"][1]["id"] = bad_iface_dup["interfaces"][0]["id"]
    with pytest.raises(SensorySiteError, match="duplicate or empty interface id"):
        validate_snapshot(bad_iface_dup)

    bad_iface_devices = _clone_snapshot()
    bad_iface_devices["interfaces"][0]["devices"] = []
    with pytest.raises(SensorySiteError, match="must list at least one device"):
        validate_snapshot(bad_iface_devices)

    bad_dev_entry = _clone_snapshot()
    bad_dev_entry["interfaces"][0]["devices"][0] = "not-a-mapping"
    with pytest.raises(SensorySiteError, match="malformed device entry"):
        validate_snapshot(bad_dev_entry)

    bad_dev_integration = _clone_snapshot()
    bad_dev_integration["interfaces"][0]["devices"][0]["integration"] = "not_integrated"
    with pytest.raises(SensorySiteError, match="integration status does not match DEVICE_CATALOG"):
        validate_snapshot(bad_dev_integration)

    bad_dev_promotion = _clone_snapshot()
    for dev in bad_dev_promotion["interfaces"][0]["devices"]:
        if dev.get("device_type") == DeviceType.SYNTHETIC_EEG.value:
            dev["public_status"] = "works_today"
    with pytest.raises(SensorySiteError, match="simulated or unintegrated device was promoted"):
        validate_snapshot(bad_dev_promotion)

    bad_loops_count = _clone_snapshot()
    bad_loops_count["loops"] = bad_loops_count["loops"][:4]
    with pytest.raises(SensorySiteError, match="expected exactly 5 closed-loop pathways"):
        validate_snapshot(bad_loops_count)

    bad_loop_entry = _clone_snapshot()
    bad_loop_entry["loops"][0] = "not-a-mapping"
    with pytest.raises(SensorySiteError, match="every loop entry must be a mapping"):
        validate_snapshot(bad_loop_entry)

    bad_loop_endpoint = _clone_snapshot()
    bad_loop_endpoint["loops"][0]["to"] = "nonexistent-organ"
    with pytest.raises(SensorySiteError, match="unknown endpoint"):
        validate_snapshot(bad_loop_endpoint)

    bad_copy = _clone_snapshot()
    bad_copy["interfaces"][0]["note"] = "Never claim clinical protocols here."
    with pytest.raises(SensorySiteError, match="forbidden public copy detected in snapshot"):
        validate_snapshot(bad_copy)


def test_validate_rendered_html_and_self_test_refusal_helpers() -> None:
    """HTML validator refuses byte overflow, inline attributes, and forbidden copy."""

    valid_html = render_html(build_snapshot())

    oversized = valid_html + ("<!-- pad -->" * 4000)
    with pytest.raises(SensorySiteError, match="exceeds HTML byte budget"):
        validate_rendered_html(oversized)

    with_handler = valid_html.replace("<main ", '<main onclick="alert(1)" ', 1)
    with pytest.raises(SensorySiteError, match="inline event handlers"):
        validate_rendered_html(with_handler)

    with_stale_copy = valid_html.replace(
        "No medical or efficacy claims.",
        "Clinical protocols advertised here.",
        1,
    )
    with pytest.raises(SensorySiteError, match="forbidden public copy detected in rendered HTML"):
        validate_rendered_html(with_stale_copy)

    with pytest.raises(SensorySiteError, match="passed without refusal"):
        _assert_refused("noop", "anything", lambda: None)

    def _raise_other() -> None:
        raise SensorySiteError("different error")

    with pytest.raises(SensorySiteError, match="raised unexpected error"):
        _assert_refused("mismatch", "expected token", _raise_other)


def test_cli_build_check_drift_self_test_and_module_entrypoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI builds deterministically, detects missing/drifted files, and runs via ``__main__``."""

    assert main(["--site", str(tmp_path)]) == 0
    assert "wrote 2 files" in capsys.readouterr().out

    assert main(["--site", str(tmp_path), "--check"]) == 0
    assert "PASS" in capsys.readouterr().out

    (tmp_path / "sensory" / "index.html").unlink()
    assert main(["--site", str(tmp_path), "--check"]) == 1
    assert "generated file is missing" in capsys.readouterr().err

    assert main(["--site", str(tmp_path)]) == 0
    capsys.readouterr()
    data_js = tmp_path / "js" / "sensory-data.js"
    data_js.write_text(data_js.read_text(encoding="utf-8") + "\n// drift\n", encoding="utf-8")
    assert main(["--site", str(tmp_path), "--check"]) == 1
    assert "committed file differs" in capsys.readouterr().err

    assert main(["--self-test"]) == 0
    assert "self-test: PASS" in capsys.readouterr().out

    monkeypatch.setattr(sys, "argv", ["public_sensory_site.py", "--self-test"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_module("tools.public_sensory_site", run_name="__main__")
    assert exited.value.code == 0


def test_sensory_html_enforces_strict_csp_and_forbids_inline_code_and_styles() -> None:
    """``sensory/index.html`` passes strict CSP, landmarks, byte budget, and zero inline code."""

    html = SENSORY_HTML.read_text(encoding="utf-8")
    assert len(html.encode("utf-8")) <= HTML_BYTE_BUDGET
    assert "<style" not in html.lower()
    assert "style=" not in html.lower()
    assert re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE) is None

    parser = SiteParser()
    parser.feed(html)
    assert validate_page_basics("sensory/index.html", parser) == []
    assert (
        validate_strict_page(
            "sensory/index.html",
            parser,
            html,
            CANONICAL_URL,
            generated_marker="generated-by: fluctara-public-sensory-v1",
        )
        == []
    )
    assert len(parser.csp_metas) == 1
    directives, issues = parse_csp_policy(parser.csp_metas[0])
    assert issues == []
    assert directives["script-src"] == ("'self'",)
    assert directives["style-src"] == ("'self'",)
    assert directives["connect-src"] == ("'none'",)
    assert directives["object-src"] == ("'none'",)


def test_sensory_scripts_make_no_network_calls_and_avoid_unsafe_dom_sinks() -> None:
    """Client scripts obey ``connect-src 'none'`` and avoid raw HTML injection sinks."""

    for script_path in (SENSORY_DATA_JS, SENSORY_MAP_JS):
        source = script_path.read_text(encoding="utf-8")
        assert "fetch(" not in source
        assert "XMLHttpRequest" not in source
        assert "WebSocket" not in source
        assert "innerHTML" not in source
        assert "outerHTML" not in source
        assert "insertAdjacentHTML" not in source


def test_sensory_visual_vocabulary_matches_canonical_figures_and_brightness_cap() -> None:
    """The sensory visual payload matches ``FIGURE_NAMES`` and ``MAXIMUM_VISUAL_BRIGHTNESS``."""

    snapshot = _load_snapshot_from_js()
    vocab = snapshot["visual_vocabulary"]
    assert isinstance(vocab, Mapping)
    assert tuple(vocab["figure_names"]) == FIGURE_NAMES
    assert vocab["max_brightness"] == MAXIMUM_VISUAL_BRIGHTNESS

    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, Sequence)
    eyes_entries = [
        item for item in interfaces if isinstance(item, Mapping) and item.get("id") == "eyes-visual"
    ]
    assert len(eyes_entries) == 1
    devices = eyes_entries[0]["devices"]
    assert isinstance(devices, Sequence)
    first_detail = str(devices[0]["detail"])
    for figure_name in FIGURE_NAMES:
        assert figure_name in first_detail


def test_sensory_css_and_js_respect_prefers_reduced_motion() -> None:
    """CSS media query and JS controller both disable animations under reduced motion."""

    css = SENSORY_CSS.read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert ".live-pulse" in css
    assert ".loop-flow" in css
    assert 'data-motion="reduced"' in css

    js = SENSORY_MAP_JS.read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in js
    assert "if (state.reducedMotion)" in js


def test_sensory_boundary_and_copy_forbid_medical_or_stale_claims() -> None:
    """Stated limits appear explicitly and no stale or medical claims leak into the bundle."""

    html = SENSORY_HTML.read_text(encoding="utf-8")
    assert "What this page does not claim" in html
    assert "not a medical device" in html.lower()

    for path in (SENSORY_HTML, SENSORY_DATA_JS, SENSORY_MAP_JS):
        lowered = path.read_text(encoding="utf-8").lower()
        for phrase in STALE_OR_UNSAFE_COPY:
            assert phrase not in lowered, f"{path.name} contains forbidden copy {phrase!r}"


def test_sensory_route_is_not_yet_linked_from_primary_nav_footer_or_landing() -> None:
    """Keep ``/sensory/`` unlinked from navigation, footer, and landing until owner approval."""

    assert all(href != "/sensory/" for href, _ in PRIMARY_NAVIGATION)
    assert all(href != "/sensory/" for _, links in FOOTER_MAP for href, _ in links)
    landing_html = (SITE / "index.html").read_text(encoding="utf-8")
    assert "/sensory/" not in landing_html

    sensory_html = SENSORY_HTML.read_text(encoding="utf-8")
    nav_match = re.search(r"<nav class=\"nav[^>]*>.*?</nav>", sensory_html, flags=re.DOTALL)
    footer_grid = re.search(
        r'<div class="footer-grid.*?(?=<div class="footer-bottom")',
        sensory_html,
        flags=re.DOTALL,
    )
    assert nav_match is not None and "/sensory/" not in nav_match.group(0)
    assert footer_grid is not None and "/sensory/" not in footer_grid.group(0)


def test_sensory_map_js_executes_cleanly_in_dom_harness() -> None:
    """Shipped ``sensory-data.js`` and ``sensory-map.js`` boot cleanly under reduced motion."""

    node = shutil.which("node")
    assert node is not None, "node is required to execute shipped site scripts"
    harness = r"""
const fs = require("fs");
const vm = require("vm");

const dataCode = fs.readFileSync(process.argv[1], "utf8");
const mapCode = fs.readFileSync(process.argv[2], "utf8");

function makeNode(tag, id) {
  const attrs = {};
  const handlers = {};
  const children = [];
  const classes = new Set();
  const node = {
    tagName: tag,
    id: id || "",
    type: "",
    hidden: false,
    tabIndex: 0,
    width: 460,
    height: 54,
    children,
    _text: "",
    get textContent() { return this._text; },
    set textContent(v) { this._text = String(v); if (v === "") children.length = 0; },
    get className() { return Array.from(classes).join(" "); },
    set className(v) {
      classes.clear();
      String(v).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
    },
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      toggle(c, force) {
        if (force === undefined) { if (classes.has(c)) classes.delete(c); else classes.add(c); }
        else if (force) classes.add(c); else classes.delete(c);
      },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); if (k === "class") this.className = v; },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
    appendChild(child) { children.push(child); return child; },
    addEventListener(ev, fn) { (handlers[ev] = handlers[ev] || []).push(fn); },
    click() {
      (handlers.click || []).forEach((fn) => fn({ currentTarget: node, preventDefault() {} }));
    },
    focus() {},
    querySelectorAll() { return children; },
    getContext() {
      return {
        clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
        strokeStyle: "", lineWidth: 1,
      };
    },
  };
  return node;
}

const ids = [
  "markers-layer", "loop-layer", "loop-list", "loop-stepper", "clear-loop-btn",
  "stepper-text", "stepper-gate", "loop-play-btn", "inventory-tbody",
  "visible-count", "wave-canvas", "motion-toggle", "mode-site-btn", "mode-app-btn",
  "live-bar", "tele-bus", "tele-worklet", "tele-audio", "tele-tactile",
  "insp-badges", "insp-title", "insp-site", "insp-desc", "insp-devices",
  "insp-note", "wave-label", "wave-stamp", "view-front", "view-back",
  "view-front-btn", "view-back-btn", "overlay-toggle-btn", "view-readout",
];
const byId = {};
for (const id of ids) byId[id] = makeNode("div", id);

let intervalCalls = 0;
const docEl = makeNode("html", "");
const sandbox = {
  window: {
    matchMedia() { return { matches: true, addEventListener() {} }; },
    getComputedStyle() { return { getPropertyValue() { return "#54dcee"; } }; },
    addEventListener() {},
    setInterval() { intervalCalls += 1; return 1; },
    clearInterval() {},
  },
  document: {
    documentElement: docEl,
    getElementById(id) { return byId[id] || null; },
    querySelectorAll() { return []; },
    createElement(tag) { return makeNode(tag, ""); },
    createElementNS(_ns, tag) { return makeNode(tag, ""); },
  },
  Math, Object, Array, Number, Boolean, String, console,
};
sandbox.self = sandbox.window;
vm.runInNewContext(dataCode, sandbox);
vm.runInNewContext(mapCode, sandbox);

// Activate a loop and try to start auto-step while prefers-reduced-motion is active.
byId["loop-list"].children[0].click();
byId["loop-play-btn"].click();

console.log(JSON.stringify({
  schema: sandbox.window.FLUCTARA_BODY_MAP.schema,
  interfaceCount: sandbox.window.FLUCTARA_BODY_MAP.interfaces.length,
  loopCount: byId["loop-list"].children.length,
  tableRowCount: byId["inventory-tbody"].children.length,
  frontMarkerCount: byId["markers-layer"].children.length,
  motionAttr: docEl.getAttribute("data-motion"),
  intervalCallsUnderReducedMotion: intervalCalls,
}));
"""
    result = subprocess.run(
        [node, "-e", harness, str(SENSORY_DATA_JS), str(SENSORY_MAP_JS)],
        check=True,
        capture_output=True,
        text=True,
    )
    summary = json.loads(result.stdout.strip())
    assert summary == {
        "schema": "fluctara.body-map.v1",
        "interfaceCount": 19,
        "loopCount": 5,
        "tableRowCount": 19,
        "frontMarkerCount": 19,
        "motionAttr": "reduced",
        "intervalCallsUnderReducedMotion": 0,
    }, summary
