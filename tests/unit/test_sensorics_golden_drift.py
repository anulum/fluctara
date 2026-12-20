# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensorics golden vector drift guard tests
"""Guard backend sensorics profiles, parsers and refusals against silent frontend drift."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tools import ci_test_shards

from fluctara.devices.golden_parity import (
    EXPECTED_MULTIMODAL_GOLDEN_SHA256,
    EXPECTED_THERMAL_GOLDEN_SHA256,
    MULTIMODAL_GOLDEN_FILENAME,
    THERMAL_GOLDEN_FILENAME,
    _require_refusal,
    build_multimodal_golden,
    render_multimodal_golden_json,
    render_thermal_golden_json,
    verify_optional_sibling_frontend_fixtures,
    verify_sensor_digests,
    verify_sensor_fixtures,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_live_backend_golden_digests_match_pinned_frontend_snapshots() -> None:
    """Live BE generation reproduces pinned digests and keeps explicit commit overrides separate."""
    assert verify_sensor_digests() == (
        EXPECTED_MULTIMODAL_GOLDEN_SHA256,
        EXPECTED_THERMAL_GOLDEN_SHA256,
    )

    multimodal_doc = build_multimodal_golden()
    rec_by_name = {item["name"]: item for item in multimodal_doc["gazepoint"]["recCases"]}
    assert rec_by_name["binocular_default_fov"]["options"] == {}
    assert rec_by_name["binocular_default_fov"]["expected"]["gazeAzimuthDeg"] == 12.5
    assert abs(rec_by_name["binocular_default_fov"]["expected"]["gazeElevationDeg"]) == 7.5
    assert "binocular_custom_fov" in rec_by_name
    assert "binocular_physical_geometry_atan2" in rec_by_name

    assert json.loads(render_multimodal_golden_json("override-multimodal-sha"))["beCommit"] == (
        "override-multimodal-sha"
    )
    assert (
        json.loads(render_thermal_golden_json("override-thermal-sha"))["beCommit"]
        == "override-thermal-sha"
    )


def test_backend_digest_mismatch_and_missing_refusal_fail_closed() -> None:
    """Digest mismatches and unrefused invalid golden cases fail closed immediately."""
    with pytest.raises(ValueError, match=MULTIMODAL_GOLDEN_FILENAME):
        verify_sensor_digests(expected_multimodal_sha256="0" * 64)

    with pytest.raises(ValueError, match=THERMAL_GOLDEN_FILENAME):
        verify_sensor_digests(expected_thermal_sha256="0" * 64)

    with pytest.raises(RuntimeError, match="unexpected_accept"):
        _require_refusal("unexpected_accept", lambda: "accepted")


def test_verify_sensor_fixtures_validates_exact_files_and_rejects_drift(
    tmp_path: Path,
) -> None:
    """Fixture directory check passes exact bytes and rejects missing or drifted files."""
    multimodal_file = tmp_path / MULTIMODAL_GOLDEN_FILENAME
    thermal_file = tmp_path / THERMAL_GOLDEN_FILENAME

    with pytest.raises(FileNotFoundError, match=MULTIMODAL_GOLDEN_FILENAME):
        verify_sensor_fixtures(tmp_path)

    multimodal_bytes = render_multimodal_golden_json().encode("utf-8")
    thermal_bytes = render_thermal_golden_json().encode("utf-8")
    multimodal_file.write_bytes(multimodal_bytes)

    with pytest.raises(FileNotFoundError, match=THERMAL_GOLDEN_FILENAME):
        verify_sensor_fixtures(tmp_path)

    thermal_file.write_bytes(thermal_bytes)
    assert verify_sensor_fixtures(tmp_path) == (
        EXPECTED_MULTIMODAL_GOLDEN_SHA256,
        EXPECTED_THERMAL_GOLDEN_SHA256,
    )

    multimodal_file.write_bytes(b"[]\n")
    with pytest.raises(ValueError, match="Expected JSON object"):
        verify_sensor_fixtures(tmp_path)

    multimodal_file.write_bytes(b'{"beCommit": "   "}\n')
    with pytest.raises(ValueError, match="beCommit"):
        verify_sensor_fixtures(tmp_path)

    multimodal_file.write_bytes(render_multimodal_golden_json("garbage-t8-sha").encode("utf-8"))
    with pytest.raises(ValueError, match="unpinned beCommit"):
        verify_sensor_fixtures(tmp_path)

    multimodal_file.write_bytes(multimodal_bytes.replace(b"\n", b"\r\n"))
    with pytest.raises(ValueError, match="raw bytes differ"):
        verify_sensor_fixtures(tmp_path)

    multimodal_file.write_bytes(multimodal_bytes.replace(b"4242", b"4243", 1))
    with pytest.raises(ValueError, match=MULTIMODAL_GOLDEN_FILENAME):
        verify_sensor_fixtures(tmp_path)

    multimodal_file.write_bytes(multimodal_bytes)
    thermal_file.write_bytes(render_thermal_golden_json("garbage-t810-sha").encode("utf-8"))
    with pytest.raises(ValueError, match="unpinned beCommit"):
        verify_sensor_fixtures(tmp_path)

    thermal_file.write_bytes(thermal_bytes.replace(b"\n", b"\r\n"))
    with pytest.raises(ValueError, match="raw bytes differ"):
        verify_sensor_fixtures(tmp_path)

    thermal_file.write_bytes(thermal_bytes.replace(b"38.5", b"38.6", 1))
    with pytest.raises(ValueError, match=THERMAL_GOLDEN_FILENAME):
        verify_sensor_fixtures(tmp_path)


def test_optional_sibling_frontend_fixtures_handles_isolated_monorepo_and_live_repo(
    tmp_path: Path,
) -> None:
    """Sibling FE check skips only absent checkouts and fails closed on partial pairs."""
    isolated_be = tmp_path / "isolated" / "FLUCTARA"
    isolated_be.mkdir(parents=True)
    assert verify_optional_sibling_frontend_fixtures(isolated_be) is False

    mono_be = tmp_path / "monorepo" / "FLUCTARA"
    mono_fe_fixtures = tmp_path / "monorepo" / "fluctara-app" / "src" / "lib" / "fixtures"
    mono_be.mkdir(parents=True)
    mono_fe_fixtures.mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match=MULTIMODAL_GOLDEN_FILENAME):
        verify_optional_sibling_frontend_fixtures(mono_be)

    (mono_fe_fixtures / MULTIMODAL_GOLDEN_FILENAME).write_bytes(
        render_multimodal_golden_json().encode("utf-8")
    )
    with pytest.raises(FileNotFoundError, match=THERMAL_GOLDEN_FILENAME):
        verify_optional_sibling_frontend_fixtures(mono_be)

    (mono_fe_fixtures / THERMAL_GOLDEN_FILENAME).write_bytes(
        render_thermal_golden_json().encode("utf-8")
    )
    assert verify_optional_sibling_frontend_fixtures(mono_be) is True

    expected_live = (REPO_ROOT.resolve().parent / "fluctara-app").exists()
    assert verify_optional_sibling_frontend_fixtures(REPO_ROOT) is expected_live


def test_ci_shard_planner_discovers_sensorics_golden_drift_test() -> None:
    """The CI test shard planner includes this drift guard module in its repository inventory."""
    assert "tests/unit/test_sensorics_golden_drift.py" in ci_test_shards.discover(REPO_ROOT)


def test_original_sensor_fixture_imports_preserve_the_wire_format(tmp_path: Path) -> None:
    """Existing Python callers and the frontend still consume the same pinned bytes."""
    from fluctara.devices import golden_parity as fixtures

    assert fixtures.build_sensorics_t8_golden() == fixtures.build_multimodal_golden()
    assert fixtures.build_sensorics_t810_thermal_golden() == fixtures.build_thermal_golden()
    (tmp_path / fixtures.T8_GOLDEN_FILENAME).write_bytes(
        fixtures.render_sensorics_t8_golden_json().encode()
    )
    (tmp_path / fixtures.T810_THERMAL_GOLDEN_FILENAME).write_bytes(
        fixtures.render_sensorics_t810_thermal_golden_json().encode()
    )
    assert (
        fixtures.verify_frontend_fixtures_dir(
            tmp_path,
            expected_t8_be_commit=fixtures.PINNED_T8_BE_COMMIT,
            expected_t810_be_commit=fixtures.PINNED_T810_THERMAL_BE_COMMIT,
        )
        == fixtures.verify_backend_golden_digests(
            expected_t8_sha256=fixtures.EXPECTED_T8_GOLDEN_SHA256,
            expected_t810_sha256=fixtures.EXPECTED_T810_THERMAL_GOLDEN_SHA256,
        )
        == verify_sensor_digests()
    )
