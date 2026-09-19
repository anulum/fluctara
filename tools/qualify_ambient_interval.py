# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Captured PCM interval qualification command
"""Qualify a bounded capture; write a new evidence file without publishing audio."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from pydantic import TypeAdapter

from fluctara.audio.ambient_chunks import AmbientChunkError
from fluctara.audio.ambient_policy import AmbientQualificationRequest, qualify_ambient_interval
from fluctara.contracts.ambient_plan_window import AmbientPlanWindow, attestation_refusal
from fluctara.contracts.ambient_qualification import AmbientWindowRequest


def main() -> int:
    """Read request JSON and channel-major f32le; return 0 for pass, 2 for refusal."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--carrier", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--capture-metadata", type=Path)
    parser.add_argument(
        "--plan-window",
        type=Path,
        help="attest the observation against the plan the capture actually played",
    )
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists; evidence must not be overwritten")
    with args.request.open("rb") as source:
        request_bytes = source.read(65_537)
    if len(request_bytes) > 65_536:
        parser.error("request exceeds 65536 bytes")
    try:
        request: AmbientQualificationRequest | AmbientWindowRequest = TypeAdapter(
            AmbientQualificationRequest | AmbientWindowRequest
        ).validate_json(request_bytes)
    except ValueError:
        parser.error("invalid qualification request")
    expected_bytes = 2 * request.frame_count * 4
    with args.carrier.open("rb") as source:
        payload = source.read(expected_bytes + 1)
    if len(payload) != expected_bytes:
        parser.error("carrier byte length does not match request")
    carrier = np.frombuffer(payload, dtype="<f4").reshape(2, request.frame_count)
    metadata = None
    if args.capture_metadata is not None:
        with args.capture_metadata.open("rb") as source:
            metadata = source.read(65_537)
    if args.plan_window is not None:
        # Attestation runs before qualification, not after: an observation that
        # the capture's own plan does not imply should never be measured, because
        # a pass would then read as evidence about audio that was never played.
        if not isinstance(request, AmbientWindowRequest):
            parser.error("--plan-window applies only to an aggregate window request")
        if metadata is None:
            parser.error("--plan-window requires --capture-metadata")
        with args.plan_window.open("rb") as source:
            window_bytes = source.read(65_537)
        if len(window_bytes) > 65_536:
            parser.error("plan window exceeds 65536 bytes")
        try:
            plan_window = AmbientPlanWindow.model_validate_json(window_bytes)
        except ValueError:
            parser.error("invalid plan window")
        refusal = attestation_refusal(
            plan_window,
            capture_metadata=metadata,
            carrier_pcm_sha256=request.carrier_pcm_sha256,
            declared=request.probes,
        )
        if refusal is not None:
            parser.error(refusal)
    try:
        result = qualify_ambient_interval(carrier, request, capture_metadata=metadata)
    except (ValueError, RuntimeError, ImportError, AmbientChunkError) as error:
        parser.error(f"qualification failed: {type(error).__name__}")
    with args.output.open("x", encoding="utf-8") as destination:
        destination.write(result.model_dump_json(indent=2) + "\n")
    print("passed" if result.passed else "refused")
    return 0 if result.passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
