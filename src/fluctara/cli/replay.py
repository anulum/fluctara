# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fixture replay commands
"""``fluctara conformance`` and ``fluctara edge-sync``: deterministic replay of a fixture suite.

Each command replays a suite JSON file, prints a concise verdict or the canonical receipt, and can
write the receipt. The two register separately so that ``fluctara --help`` keeps listing
``device-bench`` between them.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def register_conformance(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``fluctara conformance``.

    Parameters
    ----------
    sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The top-level command's subparsers.
    """
    conformance = sub.add_parser(
        "conformance",
        help="Run deterministic replay conformance for a device adapter fixture",
    )
    conformance.add_argument("--fixture", required=True, help="Conformance suite JSON path")
    conformance.add_argument("--output", help="Write the canonical receipt JSON")
    conformance.add_argument(
        "--json",
        action="store_true",
        help="Print the canonical receipt instead of a concise summary",
    )
    conformance.set_defaults(handler=handle_conformance)


def register_edge_sync(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``fluctara edge-sync``.

    Parameters
    ----------
    sub : argparse._SubParsersAction[argparse.ArgumentParser]
        The top-level command's subparsers.
    """
    edge_sync = sub.add_parser(
        "edge-sync",
        help="Replay a smartwatch edge-node sync fixture",
    )
    edge_sync.add_argument("--fixture", required=True, help="Edge-sync suite JSON path")
    edge_sync.add_argument("--output", help="Write the canonical receipt JSON")
    edge_sync.add_argument(
        "--json",
        action="store_true",
        help="Print the canonical receipt instead of a concise summary",
    )
    edge_sync.set_defaults(handler=handle_edge_sync)


def handle_conformance(args: argparse.Namespace) -> int:
    """Replay a device-adapter conformance suite and report its receipt.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``conformance`` arguments.

    Returns
    -------
    int
        ``0`` when the suite passes, ``1`` when it fails or the fixture cannot be read.

    Raises
    ------
    ValueError
        The supplied fixture lacks a conformance suite.
    """
    from fluctara.contracts.conformance import (
        AdapterConformanceSuite,
        canonical_conformance_json,
        parse_conformance_contract,
    )
    from fluctara.devices.conformance import run_conformance_suite

    try:
        fixture = Path(args.fixture)
        contract = parse_conformance_contract(fixture.read_text(encoding="utf-8"))
        if not isinstance(contract, AdapterConformanceSuite):
            raise ValueError("fixture must contain a conformance suite")
        receipt = run_conformance_suite(contract)
        rendered = canonical_conformance_json(receipt)
        if args.output is not None:
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        if args.json:
            print(rendered)
        else:
            print(
                "Replay conformance "
                f"{'passed' if receipt.passed else 'failed'}: "
                f"suite={receipt.suite_id} receipt={receipt.receipt_sha256}"
            )
            print(f"Boundary: {receipt.qualification_boundary}")
            if args.output is not None:
                print(f"Receipt: {args.output}")
        return 0 if receipt.passed else 1
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def handle_edge_sync(args: argparse.Namespace) -> int:
    """Replay a smartwatch edge-node sync suite and report its receipt.

    Parameters
    ----------
    args : argparse.Namespace
        The parsed ``edge-sync`` arguments.

    Returns
    -------
    int
        ``0`` when the suite passes, ``1`` when it fails or the fixture cannot be read.

    Raises
    ------
    ValueError
        The supplied fixture lacks an edge sync suite.
    """
    from fluctara.contracts.edge_sync import (
        EdgeSyncSuite,
        canonical_edge_sync_json,
        parse_edge_sync_contract,
    )
    from fluctara.devices.edge_sync import run_edge_sync_suite

    try:
        fixture = Path(args.fixture)
        contract = parse_edge_sync_contract(fixture.read_text(encoding="utf-8"))
        if not isinstance(contract, EdgeSyncSuite):
            raise ValueError("fixture must contain an edge-sync suite")
        receipt = run_edge_sync_suite(contract)
        rendered = canonical_edge_sync_json(receipt)
        if args.output is not None:
            output = Path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        if args.json:
            print(rendered)
        else:
            print(
                "Edge-sync replay "
                f"{'passed' if receipt.passed else 'failed'}: "
                f"suite={receipt.suite_id} receipt={receipt.receipt_sha256}"
            )
            print(f"Boundary: {receipt.qualification_boundary}")
            if args.output is not None:
                print(f"Receipt: {args.output}")
        return 0 if receipt.passed else 1
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
