# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio routing operations
"""``fluctara ops`` audio routing: inspect, probe and verify a physical multichannel route.

Inventory reads the plan's PipeWire pair without emitting audio; the probe measures the route
with a bounded low-level signal; verification checks a receipt's exact binding to the plan.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from fluctara.cli.artefacts import new_artefact_path, write_json_atomic


def register(ops_sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the audio-routing inventory, probe and verification subcommands of ``fluctara ops``.

    Parameters
    ----------
    ops_sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The ``ops`` command's subparsers.
    """
    audio_routing_inventory = ops_sub.add_parser(
        "audio-routing-inventory",
        help="Inspect an exact PipeWire playback/capture pair without emitting audio",
    )
    audio_routing_inventory.add_argument(
        "--plan", required=True, help="Private audio-routing plan JSON"
    )
    audio_routing_inventory.add_argument(
        "--output", required=True, help="New private inventory JSON path"
    )
    audio_routing_inventory.set_defaults(ops_handler=handle_audio_routing_inventory)

    audio_routing_probe = ops_sub.add_parser(
        "audio-routing-probe",
        help="Measure a physical multichannel route with a bounded low-level probe",
    )
    audio_routing_probe.add_argument(
        "--plan", required=True, help="Private audio-routing plan JSON"
    )
    audio_routing_probe.add_argument(
        "--receipt", required=True, help="New private routing receipt JSON path"
    )
    audio_routing_probe.add_argument(
        "--raw-capture",
        help="Optional new private WAVE path; plan must explicitly retain raw capture",
    )
    audio_routing_probe.set_defaults(ops_handler=handle_audio_routing_probe)

    audio_routing_verify = ops_sub.add_parser(
        "audio-routing-verify",
        help="Verify a routing receipt and its exact plan binding",
    )
    audio_routing_verify.add_argument(
        "--plan", required=True, help="Private audio-routing plan JSON"
    )
    audio_routing_verify.add_argument(
        "--receipt", required=True, help="Existing routing receipt JSON path"
    )
    audio_routing_verify.set_defaults(ops_handler=handle_audio_routing_verify)


def handle_audio_routing_inventory(args: argparse.Namespace) -> int:
    """Inspect the plan's exact PipeWire playback and capture pair and write the inventory.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops audio-routing-inventory`` arguments.

    Returns
    -------
    int
        ``0`` once the inventory is written.
    """
    from fluctara.ops.audio_routing_probe import (
        discover_pipewire_inventory,
        load_audio_routing_plan,
    )

    inventory_path = new_artefact_path(args.output)
    routing_inventory = discover_pipewire_inventory(load_audio_routing_plan(Path(args.plan)))
    write_json_atomic(inventory_path, routing_inventory.model_dump(mode="json"))
    print(
        "Audio routing inventory: "
        f"playback_channels={routing_inventory.playback.channels} "
        f"capture_channels={routing_inventory.capture.channels}"
    )
    return 0


def handle_audio_routing_probe(args: argparse.Namespace) -> int:
    """Measure the planned physical route with a bounded low-level probe and write the receipt.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops audio-routing-probe`` arguments.

    Returns
    -------
    int
        ``0`` when every route passes, ``1`` otherwise.
    """
    from fluctara.ops.audio_routing_probe import load_audio_routing_plan, run_audio_routing_probe

    probe_receipt = new_artefact_path(args.receipt)
    routing_envelope = run_audio_routing_probe(
        load_audio_routing_plan(Path(args.plan)),
        raw_capture_path=(Path(args.raw_capture) if args.raw_capture is not None else None),
    )
    write_json_atomic(probe_receipt, routing_envelope.model_dump(mode="json"))
    print(
        "Audio routing probe "
        f"{'passed' if routing_envelope.receipt.passed else 'failed'}: "
        f"routes={len(routing_envelope.receipt.routes)}"
    )
    return 0 if routing_envelope.receipt.passed else 1


def handle_audio_routing_verify(args: argparse.Namespace) -> int:
    """Verify a routing receipt and its exact binding to the plan.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``ops audio-routing-verify`` arguments.

    Returns
    -------
    int
        ``0`` when the verified receipt passed, ``1`` otherwise.
    """
    from fluctara.ops.audio_routing_probe import (
        load_audio_routing_plan,
        verify_audio_routing_envelope,
    )

    routing_envelope = verify_audio_routing_envelope(
        load_audio_routing_plan(Path(args.plan)),
        Path(args.receipt),
    )
    print(f"Audio routing receipt verified: passed={str(routing_envelope.receipt.passed).lower()}")
    return 0 if routing_envelope.receipt.passed else 1
