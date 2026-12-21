# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Approval snapshots of a qualification report and the HTTP operation table
"""Hold a qualification report and the published HTTP operation table to approved text.

The loopback timing report is evidence other systems verify by digest, so any change to its
canonical bytes must be visible and deliberate. The operation table lists every documented
HTTP operation the application publishes, so an endpoint added, removed,
renamed or given another success status shows up as a reviewed line in the snapshot diff.
See ``tests/snapshot_support.py`` for how to approve an intended change.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from fluctara.contracts.timing_qualification import canonical_timing_report_json
from fluctara.server import create_app
from fluctara.timing.analysis import build_loopback_upper_bound_report
from tests.snapshot_support import UPDATE_VARIABLE, assert_matches_snapshot


def _operation_table() -> str:
    """Render one sorted line per documented operation: method, path, operation id, success codes.

    The table is read from the OpenAPI document, which builds every lazily included router.
    Request and response schemas are left out: they depend on optional validators installed
    in the environment, while paths, operation ids and status codes do not.
    """
    spec = create_app().openapi()
    lines = []
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            codes = ",".join(sorted(code for code in operation["responses"] if code[0] in "23"))
            lines.append(f"{method.upper()} {path} {operation['operationId']} {codes or '-'}")
    return "".join(f"{line}\n" for line in sorted(lines))


def test_loopback_timing_report_keeps_its_canonical_bytes() -> None:
    """A fixed measurement yields the approved canonical report, digest included."""
    report = build_loopback_upper_bound_report(
        output_device_label="Wired Studio Headphones",
        sample_rate_hz=48_000,
        per_run_latencies_ms=[12.5, 12.75, 13.0],
        jitter_ms=0.25,
        peak_to_sidelobe_db=30.0,
        probe_kind="golay_pair_2048",
        observed_at=datetime(2026, 12, 1, 9, 30, tzinfo=UTC),
        expires_at=datetime(2027, 12, 1, 9, 30, tzinfo=UTC),
    )
    text = canonical_timing_report_json(report)
    assert_matches_snapshot("loopback_timing_report.json", text + "\n")


def test_http_operation_table_matches_the_approved_surface() -> None:
    """Every documented operation is listed in the approved table."""
    table = _operation_table()
    assert len(table.splitlines()) > 2_000
    assert_matches_snapshot("http_operations.txt", table)


def test_a_changed_report_fails_with_a_diff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The helper refuses a difference and a missing snapshot, and writes only when asked."""
    monkeypatch.delenv(UPDATE_VARIABLE, raising=False)
    with pytest.raises(AssertionError, match="no approved snapshot"):
        assert_matches_snapshot("report.txt", "a\n", directory=tmp_path)
    monkeypatch.setenv(UPDATE_VARIABLE, "1")
    assert_matches_snapshot("report.txt", "a\nb\n", directory=tmp_path)
    monkeypatch.delenv(UPDATE_VARIABLE)
    assert_matches_snapshot("report.txt", "a\nb\n", directory=tmp_path)
    with pytest.raises(AssertionError, match=r"(?s)-b\n\+c"):
        assert_matches_snapshot("report.txt", "a\nc\n", directory=tmp_path)
    with pytest.raises(AssertionError, match="must end with a newline"):
        assert_matches_snapshot("report.txt", "a", directory=tmp_path)
