# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commercial Audio Release Gate CLI
"""Build, verify, or recoverably roll back an audio release candidate."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fluctara.audio.release import (
    AudioReleaseRequest,
    load_release_candidate,
    load_rollback_candidate,
    rollback_release_candidate,
    write_release_candidate,
)


def _request(path: Path) -> AudioReleaseRequest:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("request must be a JSON object")
    return AudioReleaseRequest.from_wire(value)


def main(argv: list[str] | None = None) -> int:
    """Run the candidate gate; failures return nonzero without partial output."""

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--request", type=Path, required=True)
    build.add_argument("--source-wav", type=Path, required=True)
    build.add_argument("--output-root", type=Path, required=True)
    verify = commands.add_parser("verify")
    verify.add_argument("--candidate", type=Path, required=True)
    rollback = commands.add_parser("rollback")
    rollback.add_argument("--candidate", type=Path, required=True)
    rollback.add_argument("--rollback-root", type=Path, required=True)
    verify_rollback = commands.add_parser("verify-rollback")
    verify_rollback.add_argument("--candidate", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "build":
        candidate = write_release_candidate(
            args.source_wav, _request(args.request), args.output_root
        )
        receipt, _ = load_release_candidate(candidate)
        print(json.dumps(receipt, sort_keys=True))
    elif args.command == "verify":
        receipt, _ = load_release_candidate(args.candidate)
        print(json.dumps(receipt, sort_keys=True))
    elif args.command == "rollback":
        result = rollback_release_candidate(args.candidate, args.rollback_root)
        print(json.dumps(result, sort_keys=True))
    else:
        rollback_receipt, _, _ = load_rollback_candidate(args.candidate)
        print(json.dumps(rollback_receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
