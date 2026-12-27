# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Published sensory body map contracts
"""Exercise the versioned body map and its five published section contracts offline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from tools.public_sensory import build_lab_payload
from tools.public_sensory_content import QualificationRecord
from tools.public_sensory_site import build_snapshot, validate_snapshot

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from tests.unit.sensory_contracts import contract

SCRIPT = Path(__file__).resolve().parents[2] / "docs/site/js/sensory-data.js"
SECTIONS = {
    "loop_choreography": "loop-choreography",
    "insets": "sensory-insets",
    "layers": "sensory-layers",
    "ecosystem": "sensory-ecosystem",
    "lab": "sensory-lab",
}


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    """Check each schema and resolve all five references from this checkout."""
    documents: list[dict[str, Any]] = []
    for name in ("body-map", *SECTIONS.values()):
        schema = contract(name).schema
        assert isinstance(schema, dict)
        documents.append(schema)
    root = documents[0]
    for section, document in zip(SECTIONS, documents[1:], strict=True):
        assert root["properties"][section] == {"$ref": document["$id"]}
    registry: Registry[Any] = Registry().with_resources(
        (doc["$id"], Resource.from_contents(doc)) for doc in documents
    )
    return Draft202012Validator(root, registry=registry)


@pytest.fixture
def published() -> dict[str, Any]:
    """Read a fresh independent copy of the real public payload without executing JavaScript."""
    _, marker, tail = SCRIPT.read_text(encoding="utf-8").partition(
        "window.FLUCTARA_BODY_MAP = Object.freeze("
    )
    assert marker
    payload, end = json.JSONDecoder().raw_decode(tail)
    assert tail[end:].startswith(");")
    assert isinstance(payload, dict)
    return payload


def test_body_map_matches_the_live_catalogue(
    validator: Draft202012Validator, published: dict[str, Any]
) -> None:
    """The generated map, the shipped document and its offline schemas agree."""
    assert published == build_snapshot()
    validate_snapshot(published)
    validator.validate(published)


def test_body_map_accepts_the_placement_fallback(validator: Draft202012Validator) -> None:
    """The renderer can use the interface's own positions without figure overrides."""
    payload = build_snapshot(figure_overrides={})
    interfaces = payload["interfaces"]
    assert isinstance(interfaces, list)
    assert all("pos_by_figure" not in row for row in interfaces)
    validator.validate(payload)


def test_every_section_rejects_an_unknown_version_or_extension(
    validator: Draft202012Validator, published: dict[str, Any]
) -> None:
    """Version confusion or accidental private fields cannot cross the publication boundary."""
    published.update(schema="fluctara.body-map.v2", patient_id="unexpected")
    for key in SECTIONS:
        published[key].update(schema="unversioned", patient_id="unexpected")
    errors = {(tuple(error.path), error.validator) for error in validator.iter_errors(published)}
    for path in ((), *((key,) for key in SECTIONS)):
        assert ((*path, "schema"), "const") in errors
        assert (path, "additionalProperties") in errors


def test_rendering_contracts_reject_broken_positions_and_paths(
    validator: Draft202012Validator, published: dict[str, Any]
) -> None:
    """Corrupt one independent field on each of the actual rendering surfaces."""
    sites = published["interfaces"]
    index = next(i for i, row in enumerate(sites) if "back" in row["views"])
    site = sites[index]
    site["pos"]["front"].update(x2=34)
    site["pos"]["front"].pop("y2", None)
    del site["pos_by_figure"]["female"]["back"]
    published["anatomy"]["figures"][0]["tactile_zones"]["front"][0][2] = -1
    published["layers"]["variants"]["male"]["back"]["skeletal"]["c7_ring"] = [1]
    published["insets"]["plates"][0]["pins"][0]["x"] = 999
    route = published["loop_choreography"]["loops"]["breath-pacer"]["by_figure"]
    route["female"]["compact"]["front"]["segments"][0]["stage"] = 2
    published["live_scenarios"]["refusal"]["classes"]["audio"] = "playing"
    errors = [tuple(error.path) for error in validator.iter_errors(published)]
    assert ("interfaces", index, "pos", "front") in errors
    assert ("interfaces", index, "pos_by_figure", "female") in errors
    assert ("anatomy", "figures", 0, "tactile_zones", "front", 0, 2) in errors
    assert ("layers", "variants", "male", "back", "skeletal", "c7_ring") in errors
    assert ("insets", "plates", 0, "pins", 0, "x") in errors
    assert (
        "loop_choreography",
        "loops",
        "breath-pacer",
        "by_figure",
        "female",
        "compact",
        "front",
        "segments",
        0,
    ) in errors
    assert ("live_scenarios", "refusal", "classes", "audio") in errors


def test_route_status_and_evidence_cannot_be_promoted(
    validator: Draft202012Validator, published: dict[str, Any]
) -> None:
    """Contradictory statuses, fabricated evidence and invalid routing each produce an error."""
    published["catalog_devices"]["synthetic_eeg"]["public_status"] = "works_today"
    published["interfaces"][0]["status_counts"]["planned"] = -1
    published["loops"][0]["worklet_slot"] = False
    published["loops"][1]["id"] = published["loops"][2]["id"]
    directory = published["guide"]["device_directory"]
    index = next(i for i, row in enumerate(directory) if row["device_type"] == "synthetic_eeg")
    directory[index]["qualification"]["rung"] = 4
    published["insets"]["regional_sites"][0]["status"] = "works_today"
    lab = published["lab"]
    lab["loop_simulator"]["loops"]["sws-plas"]["refuses_a2dp"] = False
    lab["qualification_dossiers"]["synthetic_eeg"]["verified"] = True
    lab["cranial_views"]["in_ear_eeg"]["status"] = "works_today"
    lab["haptics_and_safety"]["visual_max_brightness"] = 1
    errors = [tuple(error.path) for error in validator.iter_errors(published)]
    assert ("catalog_devices", "synthetic_eeg") in errors
    assert ("interfaces", 0, "status_counts", "planned") in errors
    assert ("loops", 0, "worklet_slot") in errors
    assert ("loops",) in errors
    assert ("guide", "device_directory", index, "qualification") in errors
    assert ("insets", "regional_sites", 0, "status") in errors
    assert ("lab", "loop_simulator", "loops", "sws-plas") in errors
    assert ("lab", "qualification_dossiers", "synthetic_eeg") in errors
    assert ("lab", "cranial_views", "in_ear_eeg", "status") in errors
    assert ("lab", "haptics_and_safety", "visual_max_brightness") in errors


def test_lab_summary_requires_the_corresponding_record(
    published: dict[str, Any],
) -> None:
    """Exercise the record-present path with a synthetic qualification fixture."""
    record = QualificationRecord(
        unit_received_date="2026-12-04",
        record_url="/reliability/#test-record",
        qualified=True,
        latency_p50_ms=22,
        latency_p99_ms=34,
        jitter_ms=1.9,
        packet_loss_pct=0.04,
        tested_environment="Test fixture",
        firmware_version="test",
        evidence_sha256="a" * 64,
    )
    lab = build_lab_payload(
        DEVICE_CATALOG,
        published["interfaces"],
        published["loops"],
        records={DeviceType.POLAR_H10: record},
    )
    validator = contract("sensory-lab")
    validator.validate(lab)
    dossiers = lab["qualification_dossiers"]
    assert isinstance(dossiers, dict)
    polar = dossiers["polar_h10"]
    assert polar["verified"] is True
    polar["measured"]["evidence_sha256"] = "truncated"
    assert not validator.is_valid(lab)
    polar["measured"] = None
    assert not validator.is_valid(lab)


def test_bench_status_follows_the_evidence_stage(published: dict[str, Any]) -> None:
    """An offline consumer can reject a stage that contradicts the published bench status."""
    lab = build_lab_payload(
        DEVICE_CATALOG,
        published["interfaces"],
        published["loops"],
        records={
            DeviceType.MUSE_2: QualificationRecord(unit_received_date="2026-12-04"),
            DeviceType.POLAR_H10: QualificationRecord(record_url="/reliability/#report"),
            DeviceType.FITBIT: QualificationRecord(unit_received_date="2026-12-04"),
        },
    )
    validator = contract("sensory-lab")
    validator.validate(lab)
    dossiers = lab["qualification_dossiers"]
    assert isinstance(dossiers, dict)
    for device, state in (
        ("muse_2", "awaiting_physical_unit"),
        ("polar_h10", "unit_received"),
        ("fitbit", "record_published"),
        ("synthetic_eeg", "saved_import"),
    ):
        dossier = dossiers[device]
        previous = dossier["bench_state"]
        dossier["bench_state"] = state
        assert not validator.is_valid(lab), device
        dossier["bench_state"] = previous


def test_rig_contract_preserves_eligibility_and_selection_bounds(
    published: dict[str, Any],
) -> None:
    """Offline readers can distinguish a missing eligibility list from an empty one."""
    lab = published["lab"]
    rig = lab["rig_builder"]
    validator = contract("sensory-lab")
    validator.validate(lab)
    item = next(entry for entry in rig["items"] if entry["id"] == "callibri_ecg")
    assert item.pop("loop_site_ids") == []
    assert not validator.is_valid(lab)
    item["loop_site_ids"] = []
    rig["max_selection"] = 7
    assert not validator.is_valid(lab)
    rig["max_selection"] = 6
    rig["presets"][0]["items"] = [entry["id"] for entry in rig["items"][:7]]
    assert not validator.is_valid(lab)
