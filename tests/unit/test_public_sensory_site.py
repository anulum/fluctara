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
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from tools.public_sensory.access import profile_url
from tools.public_sensory.inventory import render_inventory, render_references
from tools.public_sensory_content import (
    INTERFACE_SPECS,
    MANUFACTURER_DISCLAIMER,
    MANUFACTURER_LINK_HINT,
    MANUFACTURER_LINKS,
    NON_PRODUCT_CATALOG_DEVICES,
    PLAIN_STATUS_LABELS,
    QUALIFICATION_RECORDS,
    SYNTHETIC_CATALOG_DEVICES,
    MarkerPlacement,
    QualificationRecord,
    RuntimeDeviceEntry,
)
from tools.public_sensory_site import (
    CANONICAL_URL,
    HTML_BYTE_BUDGET,
    SensorySiteError,
    _assert_refused,
    _project_interface,
    _resolve_interface_status,
    build,
    build_snapshot,
    check,
    main,
    project_integration_status,
    render_data_js,
    render_html,
    self_test,
    strip_line_indentation,
    validate_rendered_html,
    validate_snapshot,
)
from tools.public_site_gate import (
    DEVICE_REFERENCE_PAGES,
    DEVICE_REFERENCES,
    SENSORY_MANUFACTURER_HOSTS,
    STALE_OR_UNSAFE_COPY,
    SiteParser,
    parse_csp_policy,
    validate_page_basics,
    validate_strict_page,
)
from tools.public_site_gate import validate as validate_public_site
from tools.public_site_shell import FOOTER_MAP, PRIMARY_NAVIGATION

from fluctara.contracts.build_to_order import MAXIMUM_VISUAL_BRIGHTNESS
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType, IntegrationStatus
from fluctara.devices.catalog_reference import (
    BOARD_SOURCE,
    BRAINFLOW_VERSION,
    PROFILES,
    REVIEWED_ON,
    board_references,
)
from fluctara.visualization.vocabulary import FIGURE_NAMES

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs" / "site"
SENSORY_HTML = SITE / "sensory" / "index.html"
DIRECTORY = SITE / "sensory" / "devices"
SENSORY_CSS = SITE / "css" / "sensory.css"
SENSORY_DATA_JS = SITE / "js" / "sensory-data.js"
SENSORY_MAP_JS = SITE / "js" / "sensory-map.js"
SENSORY_LAB_JS = SITE / "js" / "sensory-lab.js"


def _published_inventory() -> str:
    """Read the published device directory in stable path order."""
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(DIRECTORY.rglob("*.html")))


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
    assert self_test() == 11


def test_every_catalog_device_is_projected_verbatim_without_status_inflation() -> None:
    """Every ``DEVICE_CATALOG`` entry keeps its verbatim ``IntegrationStatus`` with no promotion."""
    snapshot = _load_snapshot_from_js()
    catalog_devices = snapshot["catalog_devices"]
    assert isinstance(catalog_devices, Mapping)
    assert set(catalog_devices.keys()) == {dt.value for dt in DEVICE_CATALOG}
    assert len(catalog_devices) == 82
    for model in ("muse_s_bled", "muse_2_bled"):
        device = catalog_devices[model]
        assert device["integration"] == "adapter_implemented_unqualified"
        assert device["sample_rate"] == 256
        assert device["eeg_channel_count"] == 4
        (path,) = device["paths"]
        assert path["transport"] == "brainflow_local"
        assert "serial port" in path["requirement"]
    for model in ("gforce_pro", "gforce_dual"):
        device = catalog_devices[model]
        assert device["public_status"] == "planned"
        assert device["integration"] == "not_integrated"
        assert device["eeg_channel_count"] == 0
        assert device["sample_rate"] == 500
        assert "raw EMG counts" in device["paths"][0]["requirement"]
    pieeg = catalog_devices["pieeg"]
    assert pieeg["eeg_channel_count"] == 8
    assert pieeg["sample_rate"] == 250
    assert pieeg["integration"] == "not_integrated"
    assert pieeg["public_status"] == "planned"
    assert "loses EEG polarity" in pieeg["paths"][0]["requirement"]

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


@pytest.mark.parametrize(
    ("route", "change", "message"),
    [
        ("server-macro", {"from": "ears-audio"}, "expected measures"),
        ("server-macro", {"to": "chest-ecg"}, "expected acts"),
        ("server-macro", {"id": "sws-plas"}, "duplicate or unknown loop"),
        ("server-macro", {"id": None}, "duplicate or unknown loop"),
        ("server-macro", {"from": None}, "unknown endpoint"),
        ("server-macro", {"from": []}, "unknown endpoint"),
        ("server-macro", {"from": "scalp-eeg"}, "routing field from"),
        ("server-macro", {"worklet_slot": 3}, "routing field worklet_slot"),
        ("server-macro", {"secondary_to": "chest-ecg"}, "expected acts"),
        ("server-macro", {"secondary_from": "mouth-breath"}, "routing field secondary_from"),
        ("server-macro", {"max_latency_ms": -10}, "routing field max_latency_ms"),
        ("sws-plas", {"worklet_slot": False}, "routing field worklet_slot"),
        ("sws-plas", {"routing_tier": "tier2_macro_control"}, "routing field routing_tier"),
        ("theta-gamma", {"worklet_mode": "rsa_baroreflex"}, "routing field worklet_mode"),
        ("breath-pacer", {"secondary_from": "ears-audio"}, "expected measures"),
        ("rsa-01hz", {"secondary_to": "hands-haptics"}, "routing field secondary_to"),
    ],
)
def test_published_feedback_route_rejects_drift(
    route: str, change: dict[str, object], message: str
) -> None:
    """The public renderer refuses a changed routing edge or controller binding."""
    snapshot = _clone_snapshot()
    loop = next(entry for entry in snapshot["loops"] if entry["id"] == route)
    loop.update(change)
    with pytest.raises(SensorySiteError, match=message):
        render_data_js(snapshot)


@pytest.mark.parametrize(
    ("route", "field"),
    [("server-macro", "worklet_slot"), ("breath-pacer", "secondary_from"), ("rsa-01hz", "to")],
)
def test_published_feedback_route_requires_declared_fields(route: str, field: str) -> None:
    """Missing members differ from explicit null and from absent optional branches."""
    snapshot = _clone_snapshot()
    loop = next(entry for entry in snapshot["loops"] if entry["id"] == route)
    del loop[field]
    with pytest.raises(SensorySiteError, match=f"routing field {field}"):
        validate_snapshot(snapshot)


def test_published_feedback_route_respects_interface_roles() -> None:
    """Changing the direction on a site cannot silently reverse its meaning."""
    snapshot = _clone_snapshot()
    site = next(item for item in snapshot["interfaces"] if item["id"] == "mouth-breath")
    site["direction"] = "acts"
    with pytest.raises(SensorySiteError, match="expected measures"):
        validate_snapshot(snapshot)
    site["direction"] = "invalid"
    with pytest.raises(SensorySiteError, match="invalid direction"):
        validate_snapshot(snapshot)


def test_published_feedback_route_checks_the_lab_at_export() -> None:
    """The renderer validates all routes by ID and checks the lab against the same definitions."""
    snapshot = _clone_snapshot()
    snapshot["loops"].reverse()
    validate_snapshot(snapshot)
    rig = snapshot["lab"]["rig_builder"]["loop_rules"]
    breath = next(row for row in rig if row["id"] == "breath-pacer")
    del breath["secondary_source_site"]
    with pytest.raises(SensorySiteError, match="rig_builder.loop_rules"):
        render_data_js(snapshot)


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

    bad_lab = _clone_snapshot()
    bad_lab["lab"] = "not-a-mapping"
    with pytest.raises(SensorySiteError, match="lab must be a mapping"):
        validate_snapshot(bad_lab)

    bad_eco = _clone_snapshot()
    bad_eco["ecosystem"] = "not-a-mapping"
    with pytest.raises(SensorySiteError, match="ecosystem must be a mapping"):
        validate_snapshot(bad_eco)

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

    without_disclaimer = valid_html.replace(MANUFACTURER_DISCLAIMER, "No disclaimer.")
    with pytest.raises(SensorySiteError, match="manufacturer disclaimer"):
        validate_rendered_html(without_disclaimer)

    with pytest.raises(SensorySiteError, match="passed without refusal"):
        _assert_refused("noop", "anything", lambda: None)

    def _raise_other() -> None:
        """Trigger an unrelated site error to check the refusal diagnostic."""
        raise SensorySiteError("different error")

    with pytest.raises(SensorySiteError, match="raised unexpected error"):
        _assert_refused("mismatch", "expected token", _raise_other)


def test_manufacturer_links_contract_and_refusals() -> None:
    """Every real-product device has one clean HTTPS link; synthetic/protocol entries have none."""
    expected_real = set(DEVICE_CATALOG) - NON_PRODUCT_CATALOG_DEVICES
    assert set(MANUFACTURER_LINKS) == expected_real
    assert len(expected_real) == 76
    assert MANUFACTURER_LINKS[DeviceType.GFORCE_PRO].url == (
        "https://developer.oymotion.com/gForcePro/gForcePro/"
    )
    assert MANUFACTURER_LINKS[DeviceType.GFORCE_DUAL].url == (
        "https://www.oymotion.com/en/product51/171"
    )
    assert MANUFACTURER_LINKS[DeviceType.PIEEG].url == "https://www.pieeg.com/store/pieeg"
    assert SYNTHETIC_CATALOG_DEVICES <= NON_PRODUCT_CATALOG_DEVICES
    assert set(link.allowed_host for link in MANUFACTURER_LINKS.values()) == (
        SENSORY_MANUFACTURER_HOSTS
    )

    for dt, link in MANUFACTURER_LINKS.items():
        parsed = urlparse(link.url)
        assert parsed.scheme == "https", dt.value
        assert parsed.hostname == link.allowed_host, dt.value
        assert not parsed.query, dt.value
        assert not parsed.fragment, dt.value
        assert not parsed.username and not parsed.password, dt.value
        assert "/us/" not in parsed.path.lower(), dt.value
        assert "/en-us/" not in parsed.path.lower(), dt.value

    muse_s_note = "Muse S (Gen 2). Muse S Athena (board 67) supports file playback only."
    assert MANUFACTURER_LINKS[DeviceType.MUSE_S].model_note == muse_s_note
    assert MANUFACTURER_LINKS[DeviceType.GARMIN].url.startswith("https://www.garmin.com/en-GB/")
    assert MANUFACTURER_LINKS[DeviceType.SAMSUNG_HEALTH].url == (
        "https://www.samsung.com/uk/apps/samsung-health/"
    )
    assert MANUFACTURER_LINKS[DeviceType.MUSE_S].url == (
        "https://ca.choosemuse.com/pages/muse-s-gen2"
    )
    assert MANUFACTURER_LINKS[DeviceType.FITBIT].url == (
        "https://store.google.com/category/watches_trackers"
    )

    snapshot = _load_snapshot_from_js()
    assert snapshot["manufacturer_disclaimer"] == MANUFACTURER_DISCLAIMER
    cat_devices = snapshot["catalog_devices"]
    assert isinstance(cat_devices, Mapping)
    for dt in NON_PRODUCT_CATALOG_DEVICES:
        assert "manufacturer" not in cat_devices[dt.value]
    for dt in expected_real:
        assert cat_devices[dt.value]["manufacturer"] == MANUFACTURER_LINKS[dt].to_dict()
    assert cat_devices[DeviceType.MUSE_S.value]["manufacturer"]["model_note"] == muse_s_note
    assert muse_s_note in _published_inventory()
    daisy_url = "https://shop.openbci.com/products/cyton-daisy-biosensing-boards-16-channel"
    assert cat_devices[DeviceType.OPENBCI_CYTON_DAISY.value]["manufacturer"]["url"] == daisy_url
    assert f'href="{daisy_url}"' in _published_inventory()

    # Refusal checks for every manufacturer validation branch.
    bad_disc = _clone_snapshot()
    bad_disc["manufacturer_disclaimer"] = "Partnered with everyone."
    with pytest.raises(SensorySiteError, match="manufacturer_disclaimer"):
        validate_snapshot(bad_disc)

    bad_project = dict(MANUFACTURER_LINKS)
    bad_project[DeviceType.FREEEEG32] = replace(
        bad_project[DeviceType.FREEEEG32], url="https://github.com/another/project"
    )
    with pytest.raises(SensorySiteError, match="unapproved hardware project"):
        validate_snapshot(_clone_snapshot(), links=bad_project)

    missing_real = dict(MANUFACTURER_LINKS)
    missing_real.pop(DeviceType.POLAR_H10)
    with pytest.raises(SensorySiteError, match="real-product device missing manufacturer link"):
        validate_snapshot(_clone_snapshot(), links=missing_real)

    bad_host = {
        **dict(MANUFACTURER_LINKS),
        DeviceType.POLAR_H10: replace(
            MANUFACTURER_LINKS[DeviceType.POLAR_H10],
            url="https://retailer.example/polar-h10",
        ),
    }
    with pytest.raises(SensorySiteError, match="does not match allowed_host"):
        validate_snapshot(_clone_snapshot(), links=bad_host)

    with_creds = {
        **dict(MANUFACTURER_LINKS),
        DeviceType.POLAR_H10: replace(
            MANUFACTURER_LINKS[DeviceType.POLAR_H10],
            url="https://user:pass@www.polar.com/en/sensors/h10-heart-rate-sensor",
        ),
    }
    with pytest.raises(SensorySiteError, match="must not carry credentials"):
        validate_snapshot(_clone_snapshot(), links=with_creds)

    tampered_cat = _clone_snapshot()
    tampered_cat["catalog_devices"][DeviceType.POLAR_H10.value]["manufacturer"] = {
        "manufacturer": "Polar",
        "url": "https://www.polar.com/",
        "hint": MANUFACTURER_LINK_HINT,
    }
    with pytest.raises(SensorySiteError, match="manufacturer link missing or altered"):
        validate_snapshot(tampered_cat)

    synth_with_mfr = _clone_snapshot()
    synth_with_mfr["catalog_devices"][DeviceType.SYNTHETIC_EEG.value]["manufacturer"] = {
        "manufacturer": "Synthetic",
        "url": "https://example.invalid/",
        "hint": MANUFACTURER_LINK_HINT,
    }
    with pytest.raises(SensorySiteError, match="non-product device must not carry manufacturer"):
        validate_snapshot(synth_with_mfr)

    bad_counts = _clone_snapshot()
    bad_counts["interfaces"][0]["status_counts"] = {"works_today": 11, "simulated": 0, "planned": 0}
    with pytest.raises(SensorySiteError, match="status_counts differs"):
        validate_snapshot(bad_counts)

    bad_breakdown = _clone_snapshot()
    bad_breakdown["interfaces"][0]["status_breakdown"] = "✓ Adapter ready · hardware unverified"
    with pytest.raises(SensorySiteError, match="status_breakdown differs"):
        validate_snapshot(bad_breakdown)


def test_available_adapter_never_implies_verified_hardware() -> None:
    """Filters, aggregate counts and the static directory disclose the hardware limit."""
    snapshot = _load_snapshot_from_js()
    html = SENSORY_HTML.read_text(encoding="utf-8")
    label = "Adapter ready · hardware unverified"
    assert label in html
    assert not any(record.qualified for record in QUALIFICATION_RECORDS.values())
    assert "No physical device has been verified yet." in html
    assert "Works today" not in html
    assert "works today" not in str(snapshot).lower()
    assert '<option value="works_today">' + label + "</option>" in html
    for name in ("guide", "map", "lab", "ecosystem"):
        script = SENSORY_HTML.parents[1] / "js" / f"sensory-{name}.js"
        assert "works today" not in script.read_text(encoding="utf-8").lower()


def _assert_playback_and_import_labels(dt: DeviceType, block: str) -> None:
    """Check the catalogue wording for recorded data and import support."""
    if dt is DeviceType.EMOTIBIT:
        assert "Live connections are disabled" in block
        assert "Existing recordings can still be played back" in block
    if dt in {
        DeviceType.FITBIT,
        DeviceType.OURA_RING,
        DeviceType.WHOOP_BAND,
        DeviceType.WITHINGS,
    }:
        name = "Google Health" if dt is DeviceType.FITBIT else MANUFACTURER_LINKS[dt].manufacturer
        assert f"{name} import" in block and "No live stream" in block


def test_no_device_is_ever_rendered_under_a_status_other_than_its_catalogue_integration() -> None:
    """Every device carries its own catalogue status chip; mixed sites never hide planned items."""
    counts_by_integration = {status: 0 for status in IntegrationStatus}
    for info in DEVICE_CATALOG.values():
        counts_by_integration[info.integration] += 1
    assert counts_by_integration[IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED] == 38
    assert counts_by_integration[IntegrationStatus.SIMULATED] == 2
    assert counts_by_integration[IntegrationStatus.NOT_INTEGRATED] == 42

    html = _published_inventory()
    assert MANUFACTURER_DISCLAIMER in html
    assert MANUFACTURER_LINK_HINT in html

    # Check every occurrence, including a device listed on multiple body sites.
    dev_spans = re.findall(r'<span( [^>]*data-dt="[^"]+"[^>]*>.*?)</span>', html, re.DOTALL)
    inventory = _load_snapshot_from_js()["interfaces"]
    assert isinstance(inventory, list)
    assert len(dev_spans) == sum(
        bool(device.get("device_type")) for item in inventory for device in item["devices"]
    )

    seen_catalog_devices: set[str] = set()
    primary_devices_with_links: set[str] = set()
    for block in dev_spans:
        id_match = re.search(r'\bid="([^"]+)"', block)
        dt_match = re.search(r'data-dt="([^"]+)"', block)
        assert dt_match is not None
        dt_val = dt_match.group(1)
        if id_match is not None:
            assert id_match.group(1) == dt_val
        dt = DeviceType(dt_val)
        seen_catalog_devices.add(dt_val)
        expected_tier = project_integration_status(DEVICE_CATALOG[dt].integration)
        expected_chip = {
            "works_today": ("s-works", "✓ Adapter ready · hardware unverified"),
            "simulated": ("s-sim", "◈ Simulated"),
            "planned": ("s-planned", "○ Planned"),
        }[expected_tier]
        assert f'<b class="dc {expected_chip[0]}">{expected_chip[1]}</b>' in block
        _assert_playback_and_import_labels(dt, block)
        if dt in NON_PRODUCT_CATALOG_DEVICES:
            expected_links = [f"/sensory/devices/signals/#{dt_val}"] if id_match else []
            assert re.findall(r'<a href="([^"]+)"', block) == expected_links
        elif id_match is not None:
            expected_url = MANUFACTURER_LINKS[dt].url
            assert f'href="{expected_url}"' in block
            assert 'rel="noopener"' in block and 'target="_blank"' in block
            primary_devices_with_links.add(dt_val)
        else:
            assert f'href="#{dt_val}"' in block

    assert seen_catalog_devices == {dt.value for dt in DEVICE_CATALOG}
    assert primary_devices_with_links == {
        dt.value for dt in DEVICE_CATALOG if dt not in NON_PRODUCT_CATALOG_DEVICES
    }

    # Mixed sites must expose explicit breakdowns, never a single status.
    snapshot = _load_snapshot_from_js()
    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, Sequence)
    by_id = {str(item["id"]): item for item in interfaces if isinstance(item, Mapping)}
    assert (
        by_id["surface-emg"]["status_breakdown"]
        == "✓ 12 with adapters · hardware unverified · ○ 2 planned"
    )
    assert (
        by_id["scalp-eeg"]["status_breakdown"]
        == "✓ 26 with adapters · hardware unverified · ◈ 1 simulated · ○ 24 planned"
    )
    assert (
        by_id["chest-ecg"]["status_breakdown"]
        == "✓ 13 with adapters · hardware unverified · ◈ 1 simulated · ○ 6 planned"
    )
    assert (
        by_id["chest-motion"]["status_breakdown"]
        == "✓ 1 with adapters · hardware unverified · ○ 2 planned"
    )
    for site in ("chest-ecg", "chest-motion"):
        chest = by_id[site]
        assert "decode" in chest["note"]
        rows = {d["device_type"]: d for d in chest["devices"] if d.get("source") == "catalog"}
        assert rows["polar_h10"]["public_status"] == "works_today"
        for model in ("movesense_hr2", "movesense_flash"):
            assert rows[model]["public_status"] == "planned"
            assert "GSP browser pairing is unavailable" in rows[model]["detail"]
    assert (
        by_id["chest-hr"]["status_breakdown"]
        == "✓ 2 with adapters · hardware unverified · ○ 1 planned"
    )
    assert (
        by_id["chest-breath"]["status_breakdown"]
        == "✓ 1 with adapters · hardware unverified · ○ 1 planned"
    )

    # Device cards use plain customer language while keeping raw enums in technical_detail.
    for item in interfaces:
        assert isinstance(item, Mapping)
        for dev in item["devices"]:
            assert isinstance(dev, Mapping)
            detail = str(dev["detail"])
            assert "[adapter_implemented_unqualified]" not in detail
            assert "[not_integrated]" not in detail
            assert "[simulated_unqualified]" not in detail
            assert str(dev["technical_detail"])
            if dev.get("source") == "catalog":
                dt = DeviceType(str(dev["device_type"]))
                expected_plain = PLAIN_STATUS_LABELS[DEVICE_CATALOG[dt].integration.value]
                assert dev["status_plain"] == expected_plain
                assert f"integration={DEVICE_CATALOG[dt].integration.value}" in str(
                    dev["technical_detail"]
                )


def test_cli_build_check_drift_self_test_and_module_entrypoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI builds deterministically, detects missing/drifted files, and runs via ``__main__``."""
    assert main(["--site", str(tmp_path)]) == 0
    assert f"wrote {2 + len(list(DIRECTORY.rglob('*.html')))} files" in capsys.readouterr().out

    assert main(["--site", str(tmp_path), "--check"]) == 0
    assert "PASS" in capsys.readouterr().out

    stale = tmp_path / "sensory/devices/stale.html"
    stale.write_text("old directory", encoding="utf-8")
    assert "sensory/devices/stale.html: obsolete inventory page" in check(tmp_path)
    stale.unlink()
    (tmp_path / "sensory/devices/index.html").unlink()
    assert "sensory/devices/index.html: generated file is missing" in check(tmp_path)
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

    # Emulate a fresh python -m invocation after importing the builder above.
    monkeypatch.delitem(sys.modules, "tools.public_sensory_site", raising=False)
    monkeypatch.setattr(sys, "argv", ["public_sensory_site.py", "--self-test"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_module("tools.public_sensory_site", run_name="__main__")
    assert exited.value.code == 0
    assert "self-test: PASS" in capsys.readouterr().out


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
    """Also check the rig and lazy 3D scripts for device requests and network calls."""
    scripts = set((SITE / "js").glob("sensory-*.js"))
    assert {SENSORY_DATA_JS, SENSORY_MAP_JS, SENSORY_LAB_JS} <= scripts
    request = re.compile(r"\b(?:getUserMedia|getDisplayMedia|requestDevice|requestPort)\s*\(")
    for script_path in sorted(scripts):
        source = script_path.read_text(encoding="utf-8")
        assert request.search(source) is None, script_path.name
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


def test_published_visual_limits_agree_with_brightness_cap() -> None:
    """Check the three labels a visitor reads, including the curated modality table."""
    snapshot = _load_snapshot_from_js()
    ecosystem = snapshot["ecosystem"]
    lab = snapshot["lab"]
    assert isinstance(ecosystem, Mapping)
    assert isinstance(lab, Mapping)
    modalities = ecosystem["actuation_modalities"]
    items = lab["rig_builder"]["items"]
    safety = lab["haptics_and_safety"]
    assert safety["visual_max_brightness"] == MAXIMUM_VISUAL_BRIGHTNESS
    rates = [row["rate_and_unit"] for row in modalities if row["id"] == "screen-visual-act"]
    labels = [row["label"] for row in items if row["id"] == "screen_visual"]
    limits = [
        row["limit"]
        for row in safety["safety_boundaries"]
        if row["id"] == "visual_photosensitivity"
    ]
    cap = f"{MAXIMUM_VISUAL_BRIGHTNESS:g}"
    percent = f"{MAXIMUM_VISUAL_BRIGHTNESS * 100:g}%"
    assert (rates, labels, limits) == (
        [f"<= {cap} brightness · < 3 Hz cap"],
        [f"Screen Visual Pacer (<= {percent} brightness)"],
        [f"Max brightness {percent} ({cap}) · <3 Hz flash cap"],
    )


def test_sensory_css_and_js_respect_prefers_reduced_motion() -> None:
    """CSS media query and JS controller both disable animations under reduced motion."""
    css = SENSORY_CSS.read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert ".live-pulse" in css
    assert ".pk" in css
    assert ".rp" in css
    assert 'data-motion="reduced"' in css

    js = SENSORY_MAP_JS.read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in js
    assert "if (state.reducedMotion)" in js


def test_sensory_boundary_and_copy_forbid_medical_or_stale_claims() -> None:
    """Stated limits appear explicitly and no stale or medical claims leak into the bundle."""
    html = SENSORY_HTML.read_text(encoding="utf-8")
    assert "What this page does not claim" in html
    assert "not a medical device" in html.lower()

    for path in (SENSORY_HTML, SENSORY_DATA_JS, SENSORY_MAP_JS, SENSORY_LAB_JS):
        lowered = path.read_text(encoding="utf-8").lower()
        for phrase in STALE_OR_UNSAFE_COPY:
            assert phrase not in lowered, f"{path.name} contains forbidden copy {phrase!r}"


def test_sensory_route_is_linked_from_primary_nav_footer_and_landing() -> None:
    """``/sensory/`` is linked in primary navigation, footer map, and the landing page."""
    assert ("/sensory/", "Sensory") in PRIMARY_NAVIGATION
    assert any(href == "/sensory/" for _, links in FOOTER_MAP for href, _ in links)
    landing_html = (SITE / "index.html").read_text(encoding="utf-8")
    assert 'id="sensory-map"' in landing_html
    assert 'href="/sensory/"' in landing_html

    sensory_html = SENSORY_HTML.read_text(encoding="utf-8")
    nav_match = re.search(r"<nav class=\"nav[^>]*>.*?</nav>", sensory_html, flags=re.DOTALL)
    footer_grid = re.search(
        r'<div class="footer-grid.*?(?=<div class="footer-bottom")',
        sensory_html,
        flags=re.DOTALL,
    )
    assert nav_match is not None and 'href="/sensory/" aria-current="page"' in nav_match.group(0)
    assert footer_grid is not None and 'href="/sensory/"' in footer_grid.group(0)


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
        setTransform() {}, fill() {}, createLinearGradient() { return { addColorStop() {} }; },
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
    createTextNode(text) { return { nodeType: 3, textContent: String(text) }; },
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
        "interfaceCount": 20,
        "loopCount": 5,
        "tableRowCount": 20,
        "frontMarkerCount": 20,
        "motionAttr": "reduced",
        "intervalCallsUnderReducedMotion": 0,
    }, summary


def test_build_snapshot_without_figure_overrides_falls_back_to_spec_positions() -> None:
    """Empty ``figure_overrides`` omits ``pos_by_figure`` while preserving valid ``pos``."""
    snapshot = build_snapshot(figure_overrides={})
    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, list) and len(interfaces) == len(INTERFACE_SPECS)
    for item in interfaces:
        assert isinstance(item, dict)
        assert "pos_by_figure" not in item
        assert isinstance(item["pos"], dict) and item["pos"]

    # Cover subsystem wrappers and static anchor guards when this file runs standalone in CI.
    with pytest.raises(SensorySiteError, match="guide must be a mapping"):
        validate_snapshot({**snapshot, "guide": "bad"})
    with pytest.raises(SensorySiteError, match="device_directory"):
        validate_snapshot({**snapshot, "guide": {"compatibility": []}})
    with pytest.raises(SensorySiteError, match="anatomy must be a mapping"):
        validate_snapshot({**snapshot, "anatomy": "bad"})
    with pytest.raises(SensorySiteError, match="anatomy.figures"):
        validate_snapshot({**snapshot, "anatomy": {"figures": []}})
    with pytest.raises(SensorySiteError, match="layers must be a mapping"):
        validate_snapshot({**snapshot, "layers": "bad"})
    with pytest.raises(SensorySiteError, match="layers.schema"):
        validate_snapshot({**snapshot, "layers": {"schema": "bad"}})
    with pytest.raises(SensorySiteError, match="insets must be a mapping"):
        validate_snapshot({**snapshot, "insets": "bad"})
    with pytest.raises(SensorySiteError, match="insets.schema"):
        validate_snapshot({**snapshot, "insets": {"schema": "bad"}})
    with pytest.raises(SensorySiteError, match="loop_choreography must be a mapping"):
        validate_snapshot({**snapshot, "loop_choreography": "bad"})
    with pytest.raises(SensorySiteError, match="loop_choreography.schema"):
        validate_snapshot({**snapshot, "loop_choreography": {"schema": "bad"}})

    valid_html = render_html(snapshot)
    with pytest.raises(SensorySiteError, match="missing static device anchor"):
        validate_rendered_html(valid_html.replace('id="polar_h10"', 'data-x="polar_h10"', 1))
    with pytest.raises(SensorySiteError, match="missing static loop anchor"):
        validate_rendered_html(valid_html.replace('id="loop-sws-plas"', 'data-x="loop-sws"', 1))


def test_shell_indentation_is_stripped_only_where_whitespace_collapses() -> None:
    """Leading spaces go from every line; a preformatted element refuses the strip."""
    assert strip_line_indentation("<head>\n  <meta>\n    <title>x</title>\n</head>") == (
        "<head>\n<meta>\n<title>x</title>\n</head>"
    )
    for preformatted in ("<pre>\n  kept</pre>", "<TEXTAREA>\n  kept</TEXTAREA>"):
        with pytest.raises(SensorySiteError, match="preformatted text"):
            strip_line_indentation(preformatted)


def test_generated_device_rows_carry_no_class_and_no_indentation() -> None:
    """The committed page spends no bytes on the device-row class or on line indentation."""
    html = SENSORY_HTML.read_text(encoding="utf-8")
    assert 'class="tbl-dev"' not in html
    assert not [line for line in html.split("\n") if line.startswith(" ")]


def test_public_site_follows_guide_fragments_from_a_relative_root() -> None:
    """Follow links from the current working directory to the actual published pages."""
    relative = SITE.relative_to(Path.cwd(), walk_up=True)
    assert validate_public_site(relative) == []


def test_published_access_notes_match_the_reviewed_model_and_sources() -> None:
    """Every model and family can be reached by name, including file-only models."""
    pages = render_references(HTML_BYTE_BUDGET, site_root=SITE)
    assert set(pages) == DEVICE_REFERENCE_PAGES
    sitemap = (SITE / "sitemap.xml").read_text(encoding="utf-8")
    for relative, html in pages.items():
        url = "/" + relative.removesuffix("index.html")
        assert (SITE / relative).read_text(encoding="utf-8") == html
        assert html.count(f'href="{url}" aria-current="page"') == 1
        assert f"<time>{REVIEWED_ON}</time>" in html
        assert f"<loc>https://fluctara.com{url}</loc>" in sitemap
        assert len(html.encode()) <= HTML_BYTE_BUDGET
    largest = max(len(html.encode()) for html in pages.values())
    assert render_references(largest, site_root=SITE) == pages
    with pytest.raises(ValueError, match="exceeds HTML byte budget"):
        render_references(largest - 1, site_root=SITE)

    assert {BOARD_SOURCE} | {
        url for profile in PROFILES for _, url in profile.sources
    } == DEVICE_REFERENCES
    inventory = _published_inventory()
    targets: list[str] = []
    for profile in PROFILES:
        for key in profile.devices:
            url = profile_url(key)
            route, fragment = url.split("#")
            assert key == fragment
            guide = pages[route.lstrip("/") + "index.html"]
            model = DEVICE_CATALOG[DeviceType(key)]
            name = escape(model.display_name, quote=False)
            assert f'<a href="{url}">{name}</a>' in inventory
            articles = re.findall(r"<article>(.*?)</article>", guide, re.DOTALL)
            (article,) = [item for item in articles if f'id="{key}"' in item]
            assert f"<h2>{escape(profile.title)}</h2>" in article
            assert f'<li id="{key}" tabindex="-1">{escape(model.display_name)}' in article
            if model.board_id >= 0:
                assert f'href="/sensory/devices/recordings/#board-{model.board_id}"' in article
            if model.brainflow_replayable and not model.brainflow_connectable:
                assert "Local file only · no live connection" in article
            for fact in (
                profile.protocol,
                profile.account,
                profile.terms,
                profile.availability,
                profile.regions,
            ):
                assert escape(fact) in article
            for label, source in profile.sources:
                assert f'href="{escape(source)}" rel="noreferrer">{escape(label)}</a>' in article
            targets.append(key)
    assert len(targets) == len(set(targets)) == len(DEVICE_CATALOG)
    assert set(targets) == {model.value for model in DEVICE_CATALOG}


def test_recording_guide_distinguishes_all_board_paths() -> None:
    """A board link must not imply that a local capture is available."""
    html = (DIRECTORY / "recordings/index.html").read_text(encoding="utf-8")
    assert f'href="{BOARD_SOURCE}" rel="noreferrer">BrainFlow {BRAINFLOW_VERSION}' in html
    rows = re.findall(r'<li id="board-(\d+)" tabindex="-1">(.*?)</li>', html)
    assert len(rows) == len(dict(rows)) == 63
    for board in board_references():
        board_id = board["board_id"]
        row = dict(rows)[str(board_id)]
        assert f"ID {board_id}</span>" in row
        assert escape(board["display_name"]) in row
        if (key := board["device_type"]) is None:
            assert "<a " not in row
        else:
            assert f'href="{profile_url(key)}"' in row
        if board["local_adapter"]:
            assert board["file_replay"]
            expected = "Local adapter and file replay"
        elif board["file_replay"]:
            expected = "File replay only"
        else:
            expected = "No local adapter or file replay"
        assert f"<small>{expected}</small>" in row


def test_directory_links_survive_family_split_and_page_limits() -> None:
    """Exercise real catalogue links on both sides of the directory size limit."""
    snapshot = _load_snapshot_from_js()
    full = render_inventory(snapshot, HTML_BYTE_BUDGET, site_root=SITE)
    main = SENSORY_HTML.read_text(encoding="utf-8")
    assert len(full.site_urls) == len(INTERFACE_SPECS)
    assert full.legacy_links in main
    for site, url in full.site_urls.items():
        assert url.endswith(f"#site-{site}")
        assert main.count(f'<td><a href="{url}">') == 1
    for relative, content in full.pages.items():
        assert (SITE / relative).read_text(encoding="utf-8") == content
        assert f"<loc>https://fluctara.com/{relative.removesuffix('index.html')}</loc>" in (
            SITE / "sitemap.xml"
        ).read_text(encoding="utf-8")
    # The live catalogue may already span families. Test the exact byte where
    # its single page fits and where a one-byte reduction forces a split.
    total = sum(len(page.encode()) for page in full.pages.values())
    single = render_inventory(snapshot, total)
    assert len(single.pages) == 1
    size = len(single.pages["sensory/devices/index.html"].encode())
    assert render_inventory(snapshot, size) == single
    split = render_inventory(snapshot, size - 1)
    assert len(split.pages) == 4
    for directory, limit in ((full, HTML_BYTE_BUDGET), (single, size), (split, size - 1)):
        for site_id, label in (
            ("forehead-fnirs", "Forehead · fNIRS"),
            ("forehead-ppg", "Forehead · PPG (Headband)"),
            ("scalp-eeg", "Scalp"),
        ):
            url = directory.site_urls[site_id]
            route, fragment = url.split("#")
            page = directory.pages[route.lstrip("/") + "index.html"]
            assert f'<a href="#{fragment}">{label} (' in page
            assert f'<section id="{fragment}"><h2>{label}</h2>' in page
            if len(directory.pages) > 1:
                assert (
                    f'<a href="{url}">{label}</a>' in directory.pages["sensory/devices/index.html"]
                )
        targets = re.findall(r'<a id="([^"]+)" href="([^"]+)">', directory.legacy_links)
        assert {device for device, _ in targets} == {dt.value for dt in DEVICE_CATALOG}
        assert len(targets) == len(DEVICE_CATALOG)
        assert set(directory.site_urls) == {spec.id for spec in INTERFACE_SPECS}
        for key, url in [*targets, *directory.site_urls.items()]:
            route, fragment = url.split("#")
            assert fragment == (f"site-{key}" if key in directory.site_urls else key)
            page = directory.pages[route.lstrip("/") + "index.html"]
            assert page.count(f' id="{fragment}"') == 1
            assert len(page.encode()) <= limit
    with pytest.raises(ValueError, match="exceeds HTML byte budget"):
        render_inventory(snapshot, 1)


def test_cloud_imports_share_one_wrist_destination() -> None:
    """Publishing another wrist section must fail before its anchor becomes ambiguous."""
    snapshot = _load_snapshot_from_js()
    interfaces = snapshot["interfaces"]
    assert isinstance(interfaces, list)
    wrist = next(item for item in interfaces if item["id"] == "wrist-wearables")
    for selected in ([wrist], interfaces):
        directory = render_inventory({**snapshot, "interfaces": selected}, HTML_BYTE_BUDGET)
        route, fragment = directory.site_urls["wrist-wearables"].split("#")
        page = directory.pages[route.lstrip("/") + "index.html"]
        assert page.count(f'id="{fragment}"') == 1
        for kind in ("fitbit", "oura_ring", "whoop_band", "withings"):
            assert f'href="{route}#{kind}"' in directory.legacy_links
            assert page.count(f'id="{kind}"') == 1
    with pytest.raises(ValueError, match="duplicate ids: .*site-wrist-wearables"):
        render_inventory({**snapshot, "interfaces": [*interfaces, wrist]}, HTML_BYTE_BUDGET)


def test_site_build_and_check_use_the_same_qualification_records(tmp_path: Path) -> None:
    """Render custom evidence end to end and detect a change of the source catalogue."""
    records = {
        DeviceType.MUSE_2: QualificationRecord(unit_received_date="2026-12-04"),
        DeviceType.POLAR_H10: QualificationRecord(
            record_url="/reliability/#example", qualified=True, evidence_sha256="f" * 64
        ),
    }
    build(tmp_path, records=records)
    assert check(tmp_path, records=records) == []
    html = (tmp_path / "sensory/index.html").read_text(encoding="utf-8")
    assert "Hardware qualification requires independent evidence." in html
    assert "No physical device has been verified yet." not in html
    assert "Every implemented adapter sits at rung 1" not in html
    assert "not a medical device" in html
    drift = check(tmp_path)
    assert any("js/sensory-data.js" in line for line in drift)
    assert any("sensory/index.html" in line for line in drift)
    with pytest.raises(SensorySiteError, match="qualification"):
        render_data_js(build_snapshot(records=records))
    assert check(SITE) == []
