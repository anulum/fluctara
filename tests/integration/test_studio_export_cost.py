# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real local export pipeline cost observations
"""Measure complete account admission, native worker, codec, custody and delivery."""

from __future__ import annotations

import hashlib
import json
import os
import resource
import time
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.contracts.studio_export import StudioExportJob
from fluctara.studio.export_lifecycle import stop_studio_exports
from tests.integration.test_studio_exports_api import export_client as export_client


@pytest.mark.parametrize("duration", [1, 30, 300])
@pytest.mark.parametrize("format_name", ["wav", "flac", "mp3"])
def test_complete_local_pipeline_cost(
    export_client: TestClient, tmp_path: Path, duration: int, format_name: str
) -> None:
    """Observe actual bounded execution at three durations without asserting a hosted SLA.

    Parameters
    ----------
    export_client : TestClient
        Genuine mounted authentication, SQL, membership and Studio lifecycle.
    tmp_path : Path
        Private Samsung fixture directory for this observation's metadata.
    duration : int
        Authored seconds, up to the current default 300-second admission limit.
    format_name : str
        Actual supported codec with a declared 24-bit master.
    """
    base = "/api/v1/studio/exports"
    saved = export_client.post(
        "/api/v1/studio/projects",
        json={
            "idempotency_key": "local-cost-source",
            "content": {
                "title": "Local bounded cost source",
                "settings": {
                    "generator": "binaural",
                    "parameters": {"duration_s": duration, "sample_rate": 44100},
                },
            },
        },
    )
    assert saved.status_code == 201, saved.text
    revision = saved.json()
    parent_before = resource.getrusage(resource.RUSAGE_SELF)
    children_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    started = time.perf_counter_ns()
    admitted = export_client.post(
        base,
        json={
            "idempotency_key": "local-cost-export",
            "project_id": revision["project_id"],
            "revision": revision["revision"],
            "content_sha256": revision["sha256"],
            "settings": {"format": format_name, "bit_depth": 24},
        },
    )
    assert admitted.status_code == 202, admitted.text
    admission_done = time.perf_counter_ns()
    job = StudioExportJob.model_validate_json(admitted.content)
    deadline = time.monotonic() + int(os.environ.get("FLUCTARA_STUDIO_EXPORT_JOB_SECONDS", "120"))
    while job.state in {"queued", "running"}:
        assert time.monotonic() < deadline, "Actual cost job exceeded its finite runtime budget"
        time.sleep(0.05)
        observed = export_client.get(f"{base}/{job.operation_id}")
        assert observed.status_code == 200, observed.text
        job = StudioExportJob.model_validate_json(observed.content)
    assert job.state == "succeeded", job.failure
    assert job.receipt is not None
    completed = time.perf_counter_ns()
    access = export_client.post(f"{base}/{job.operation_id}/download-access")
    assert access.status_code == 200, access.text
    delivered = export_client.get(
        f"{base}/{job.operation_id}/download",
        headers={"X-Fluctara-Export-Ticket": access.json()["ticket"]},
    )
    assert delivered.status_code == 200, delivered.text
    downloaded = time.perf_counter_ns()
    assert hashlib.sha256(delivered.content).hexdigest() == job.receipt.artifact.artifact_sha256
    decoded, rate = sf.read(BytesIO(delivered.content), always_2d=True)
    assert rate == 44100 and decoded.shape == (duration * rate, 2)
    assert np.isfinite(decoded).all() and np.max(np.abs(decoded)) > 0.05
    decoded_at = time.perf_counter_ns()
    assert isinstance(export_client.app, FastAPI)
    stop_studio_exports(export_client.app)
    assert not hasattr(export_client.app.state, "studio_export_stores")
    finished = time.perf_counter_ns()
    parent_after = resource.getrusage(resource.RUSAGE_SELF)
    children_after = resource.getrusage(resource.RUSAGE_CHILDREN)
    observation = {
        "schema_version": "fluctara.studio-local-pipeline-cost.v1",
        "basis": (
            "Shared Samsung host, no CPU isolation; testclient HTTP, "
            "actual native child/codec/custody; no hosted SLA"
        ),
        "duration_seconds": duration,
        "format": format_name,
        "bit_depth": 24,
        "frames": job.manifest.frame_count,
        "artifact_bytes": len(delivered.content),
        "manifest_sha256": job.manifest_sha256,
        "resource_usage": {
            "basis": (
                "Linux getrusage; RSS is a process-lifetime high-water mark, "
                "not a job allocation delta"
            ),
            "rss_unit": "KiB",
            "parent": {
                "user_cpu_seconds": parent_after.ru_utime - parent_before.ru_utime,
                "system_cpu_seconds": parent_after.ru_stime - parent_before.ru_stime,
                "max_rss_before": parent_before.ru_maxrss,
                "max_rss_after": parent_after.ru_maxrss,
            },
            "waited_children": {
                "user_cpu_seconds": children_after.ru_utime - children_before.ru_utime,
                "system_cpu_seconds": children_after.ru_stime - children_before.ru_stime,
                "max_rss_before": children_before.ru_maxrss,
                "max_rss_after": children_after.ru_maxrss,
            },
        },
        "receipt": job.receipt.model_dump(mode="json"),
        "elapsed_ns": {
            "admission": admission_done - started,
            "worker_codec_publication": completed - admission_done,
            "permission_verified_download": downloaded - completed,
            "digest_decode_check": decoded_at - downloaded,
            "confirmed_controller_cleanup": finished - decoded_at,
            "total": finished - started,
        },
    }
    with (tmp_path / "pipeline-cost.json").open("x") as output:
        json.dump(observation, output, indent=2)
        output.write("\n")
