# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench CLI Parser
"""Argument parser registration for ``fluctara device-bench`` subcommands.

Kept separate from :mod:`fluctara.devices.bench.commands` so the top-level CLI
can build its help tree without importing BrainFlow, pylsl, or NumPy until a
bench subcommand is actually invoked.
"""

from __future__ import annotations

import argparse

#: Unit acquisition kinds; equal to ``UnitAcquisition`` in the device-bench contract.
BENCH_ACQUISITIONS = ("loan", "purchase", "donation")


def add_device_bench_parser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register ``device-bench`` and its subcommands; their handlers load on use."""
    bench = sub.add_parser(
        "device-bench",
        help="Record, replay, evaluate and verify device bench evidence",
    )
    commands = bench.add_subparsers(dest="bench_command")
    procedures = commands.add_parser("procedures", help="List procedures and cited sources")
    procedures.add_argument("--json", action="store_true", help="Print the listing as JSON")

    inventory = commands.add_parser("inventory", help="Write a sealed unit inventory entry")
    inventory.add_argument("--entry-id", required=True, help="Inventory entry identifier")
    inventory.add_argument("--device", required=True, help="Catalogue device type")
    inventory.add_argument(
        "--unit-serial", required=True, help="Unit serial; only its digest is written"
    )
    inventory.add_argument("--received-on", required=True, help="Receipt date, YYYY-MM-DD")
    inventory.add_argument("--acquisition", required=True, choices=BENCH_ACQUISITIONS)
    inventory.add_argument("--supplier", required=True, help="Who supplied the unit")
    inventory.add_argument("--output", required=True, help="New inventory entry JSON path")

    capture = commands.add_parser("capture", help="Record a BrainFlow or LSL bench session")
    capture.add_argument("--device", required=True, help="Catalogue device type")
    capture.add_argument("--capture-id", required=True, help="Capture identifier")
    capture.add_argument("--duration-s", required=True, type=float, help="Session seconds")
    capture.add_argument(
        "--unit-serial", required=True, help="Unit serial; only its digest is written"
    )
    capture.add_argument("--firmware-version", required=True, help="Unit firmware version")
    capture.add_argument("--site-id", required=True, help="Bench site identifier")
    capture.add_argument("--hardware-revision", help="Unit hardware revision")
    capture.add_argument("--serial-port", help="BrainFlow serial port of the unit")
    capture.add_argument("--mac-address", help="BrainFlow MAC address of the unit")
    capture.add_argument(
        "--lsl-stream-type",
        default="EEG",
        help="LSL stream type to capture when --device selects an LSL path",
    )
    capture.add_argument(
        "--lsl-stream-name",
        help="Optional LSL stream name filter when --device selects an LSL path",
    )
    capture.add_argument(
        "--synthetic-board",
        action="store_true",
        help="Rehearse on a synthetic source; the capture can never pass",
    )
    capture.add_argument("--output", required=True, help="New capture JSON path (mode 0600)")

    replay = commands.add_parser(
        "replay", help="Replay a BrainFlow or LSL capture through the adapter"
    )
    replay.add_argument("--capture", required=True, help="Capture JSON path")
    replay.add_argument("--output", help="Write the conformance receipt JSON")
    replay.add_argument("--json", action="store_true", help="Print the canonical receipt")

    evaluate = commands.add_parser("evaluate", help="Evaluate a capture into a sealed record")
    evaluate.add_argument("--capture", required=True, help="Capture JSON path")
    evaluate.add_argument("--record-id", required=True, help="Record identifier")
    evaluate.add_argument("--operator-id", required=True, help="Bench operator identifier")
    evaluate.add_argument(
        "--limitation",
        required=True,
        action="append",
        help="Limitation stated in the record; repeat for each",
    )
    evaluate.add_argument("--output", help="Write the sealed record JSON")
    evaluate.add_argument("--json", action="store_true", help="Print the canonical record")

    verify = commands.add_parser("verify", help="Re-validate captures, records and inventory")
    verify.add_argument("paths", nargs="+", help="Bench contract JSON files")

    ladder = commands.add_parser("ladder", help="Derive each device path's qualification rung")
    ladder.add_argument(
        "--evidence",
        default="operations/evidence/device_bench",
        help="Committed evidence directory",
    )
    ladder.add_argument("--json", action="store_true", help="Print the ladder as JSON")
    return bench
