# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio export load baseline
"""Drive saved Studio exports through the real authenticated HTTP service."""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import TypeAdapter, ValidationError

from fluctara.contracts.studio_export import StudioExportDownloadAccess, StudioExportJob
from fluctara.studio.store import StudioRevision

SCENARIO = "studio_export"
EXPORT_ROUTE = "/api/v1/studio/exports"
EXPORT_CONTENT = {
    "title": "Synthetic Studio load-baseline project",
    "settings": {
        "generator": "binaural",
        "parameters": {"duration_s": 2.0, "sample_rate": 44_100},
    },
}
EXPORT_SETTINGS = {"format": "wav", "bit_depth": 16}
POLL_INTERVAL_S = 0.05
JOB_DEADLINE_S = 30.0
UNSETTLED = "studio export unsettled:"
_REVISION = TypeAdapter(StudioRevision)


class ExportSamples(Protocol):
    """Collect the same outcomes as the other load scenarios."""

    throttled: int

    def ok(self, latency_ms: float) -> None:
        """Record one completed, verified job."""

    def error(self, reason: str) -> None:
        """Record one finite failure using a credential-free reason."""


@dataclass(frozen=True)
class ExportProject:
    """A synthetic account's authorization and its saved revision."""

    token: str
    revision: StudioRevision


async def prepare_projects(base_url: str, tokens: Sequence[str]) -> list[ExportProject]:
    """Save each new virtual user's immutable input outside the timed interval."""
    projects = []
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
        for token in tokens:
            response = await client.post(
                "/api/v1/studio/projects",
                headers={"Authorization": f"Bearer {token}"},
                json={"idempotency_key": "studio-load-baseline", "content": EXPORT_CONTENT},
            )
            if response.status_code != 201:
                raise RuntimeError(
                    f"Studio project preparation returned HTTP {response.status_code}"
                )
            projects.append(ExportProject(token, _REVISION.validate_json(response.content)))
    return projects


async def _read_download(
    client: httpx.AsyncClient, path: str, job: StudioExportJob, headers: dict[str, str]
) -> str | None:
    """Verify a real download against the receipt and the declared WAV format."""
    ticket_response = await client.post(f"{path}/download-access", headers=headers)
    if ticket_response.status_code != 200:
        return f"studio export download access: HTTP {ticket_response.status_code}"
    ticket = StudioExportDownloadAccess.model_validate_json(ticket_response.content)
    response = await client.get(
        f"{path}/download", headers={**headers, "X-Fluctara-Export-Ticket": ticket.ticket}
    )
    if response.status_code != 200:
        return f"studio export download: HTTP {response.status_code}"
    data = response.content
    receipt = job.receipt
    if (
        receipt is None
        or data[:4] != b"RIFF"
        or data[8:12] != b"WAVE"
        or hashlib.sha256(data).hexdigest() != receipt.artifact.artifact_sha256
    ):
        return "studio export download: WAV receipt mismatch"
    return None


async def _run_user(
    client: httpx.AsyncClient, project: ExportProject, stop_at: float, samples: ExportSamples
) -> None:
    """Keep one export in flight per account, then wait for its persisted result."""
    headers = {"Authorization": f"Bearer {project.token}"}
    revision = project.revision
    while time.monotonic() < stop_at:
        started = time.perf_counter()
        # An interrupted request can leave a queued job; end this ramp after an
        # uncertain submission or poll so its work cannot contaminate another level.
        phase = UNSETTLED
        try:
            async with asyncio.timeout(JOB_DEADLINE_S):
                response = await client.post(
                    EXPORT_ROUTE,
                    headers=headers,
                    json={
                        "idempotency_key": uuid.uuid4().hex,
                        "project_id": revision.project_id,
                        "revision": revision.revision,
                        "content_sha256": revision.sha256,
                        "settings": EXPORT_SETTINGS,
                    },
                )
                if response.status_code == 429:
                    samples.throttled += 1
                    return
                if response.status_code != 202:
                    label = (
                        UNSETTLED if response.status_code >= 500 else "studio export submission:"
                    )
                    samples.error(f"{label} HTTP {response.status_code}")
                    return
                job = StudioExportJob.model_validate_json(response.content)
                path = f"{EXPORT_ROUTE}/{job.operation_id}"
                while job.state in {"queued", "running"}:
                    await asyncio.sleep(POLL_INTERVAL_S)
                    status = await client.get(path, headers=headers)
                    if status.status_code != 200:
                        samples.error(f"{phase} polling HTTP {status.status_code}")
                        return
                    job = StudioExportJob.model_validate_json(status.content)
                phase = "studio export download:"
                if job.state != "succeeded":
                    samples.error(f"studio export job {job.state}")
                    return
                problem = await _read_download(client, path, job, headers)
                if problem is not None:
                    samples.error(problem)
                    return
        except (TimeoutError, httpx.HTTPError, ValidationError) as exc:
            samples.error(f"{phase} {type(exc).__name__}")
            return
        samples.ok((time.perf_counter() - started) * 1000.0)


async def run_exports(
    base_url: str, projects: Sequence[ExportProject], duration_s: float, samples: ExportSamples
) -> None:
    """Run closed-loop export users and drain each user before returning."""
    limits = httpx.Limits(max_connections=len(projects), max_keepalive_connections=len(projects))
    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=10.0) as client:
        stop_at = time.monotonic() + duration_s
        await asyncio.gather(
            *(_run_user(client, project, stop_at, samples) for project in projects)
        )
