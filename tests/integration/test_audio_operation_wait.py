# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio operation long polling
"""Follow a durable reservation through a timeout and an explicit release."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from fluctara.api.v1.audio import NoiseRequest
from fluctara.billing.resource_ledger import ResourceIntent, ResourceLedger
from fluctara.billing.resource_queue import request_digest


def test_wait_preserves_capacity_until_reconciliation(
    render_client: TestClient, tmp_path: Path
) -> None:
    """Keep a pre-queue reservation stable until another request reconciles it.

    A reservation without a stored render request cannot be picked up by a
    dispatcher. The short poll can therefore expire naturally while a second
    reader follows the same operation through release.
    """
    client = render_client
    usage_url = "/api/v1/audio/usage"
    initial = client.get(usage_url)
    assert initial.status_code == 200
    capacity = initial.json()
    owner = "test_user"
    request = NoiseRequest.model_validate({"duration_s": 0.1, "sample_rate": 8000})
    digest = request_digest(
        {
            "schema": "audio-render.v1",
            "path": "/api/v1/audio/noise",
            "body": request.model_dump(mode="json"),
        }
    )
    with closing(ResourceLedger(str(tmp_path / "billing.db"))) as ledger:
        now = int(time.time())
        start, end = ledger.technical_window(owner, now=now)
        operation = ledger.reserve(
            ResourceIntent(
                owner,
                "waiting-noise",
                "audio_generations",
                digest,
                "technical-capacity.v1",
                capacity["tier"],
                start,
                end,
                capacity["limit"],
            ),
            now=now,
        )

    url = f"/api/v1/audio/operations/{operation.operation_id}"
    receipt = client.get(url)
    assert receipt.status_code == 200
    assert receipt.json()["state"] == "waiting"
    assert receipt.json()["queued_ahead"] is None
    reserved = client.get(usage_url).json()
    assert reserved["remaining"] == capacity["remaining"] - 1
    assert reserved["reserved"] == 1

    with ThreadPoolExecutor(max_workers=1) as reader:
        following = reader.submit(client.get, url, params={"wait": 10})
        started = time.monotonic()
        unchanged = client.get(url, params={"wait": 1})
        elapsed = time.monotonic() - started
        assert unchanged.status_code == 200
        assert unchanged.json() == receipt.json()
        assert unchanged.headers["cache-control"] == "private, no-store"
        assert elapsed >= 1
        assert client.get(usage_url).json() == reserved
        assert not following.done()
        released = client.post(f"{url}/reconcile")
        assert released.status_code == 200
        assert released.json()["state"] == "released"
        observed = following.result()
    assert observed.status_code == 200
    assert observed.json() == released.json()
    assert client.get(f"{url}/result").status_code == 410
    final = client.get(usage_url).json()
    assert final["remaining"] == capacity["remaining"]
    assert final["reserved"] == final["running"] == final["completed"] == 0
