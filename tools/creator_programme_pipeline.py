# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Curated Creator Programme Pipeline CLI
"""Review, withdraw, verify, or reconcile a local creator candidate."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from fluctara.programmes.creator_pipeline import (
    CreatorPipelineReceiptV1,
    RoyaltyReconciliationV1,
    canonical_creator_pipeline_json,
    load_creator_receipt,
    load_creator_review,
    load_creator_submission,
    reconcile_royalties,
    review_creator_submission,
    withdraw_creator_submission,
    write_creator_receipt,
)


def main(argv: list[str] | None = None) -> int:
    """Run the offline creator programme lifecycle."""

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    review = commands.add_parser("review")
    review.add_argument("--receipt-id", required=True)
    review.add_argument("--recorded-at", required=True)
    review.add_argument("--submission", type=Path, required=True)
    review.add_argument("--intake-root", type=Path, required=True)
    review.add_argument("--candidate", type=Path, required=True)
    review.add_argument("--rights-review", type=Path, required=True)
    review.add_argument("--programme-review", type=Path, required=True)
    review.add_argument("--previous-receipt", type=Path)
    review.add_argument("--output", type=Path, required=True)

    withdraw = commands.add_parser("withdraw")
    withdraw.add_argument("--receipt-id", required=True)
    withdraw.add_argument("--recorded-at", required=True)
    withdraw.add_argument("--previous-receipt", type=Path, required=True)
    withdraw.add_argument("--candidate", type=Path, required=True)
    withdraw.add_argument("--actor-id", required=True)
    withdraw.add_argument("--reason", required=True)
    withdraw.add_argument("--output", type=Path, required=True)

    verify = commands.add_parser("verify")
    verify.add_argument("--receipt", type=Path, required=True)

    reconcile = commands.add_parser("reconcile")
    reconcile.add_argument("--receipt", type=Path, required=True)
    reconcile.add_argument("--statement-id", required=True)
    reconcile.add_argument("--currency", required=True)
    reconcile.add_argument("--royalty-pool-minor", type=int, required=True)

    args = parser.parse_args(argv)
    result: CreatorPipelineReceiptV1 | RoyaltyReconciliationV1
    if args.command == "review":
        previous = (
            None if args.previous_receipt is None else load_creator_receipt(args.previous_receipt)
        )
        result = review_creator_submission(
            receipt_id=args.receipt_id,
            recorded_at=datetime.fromisoformat(args.recorded_at),
            submission=load_creator_submission(args.submission),
            intake_root=args.intake_root,
            candidate_dir=args.candidate,
            rights_review=load_creator_review(args.rights_review),
            programme_review=load_creator_review(args.programme_review),
            previous_receipt=previous,
        )
        write_creator_receipt(args.output, result)
    elif args.command == "withdraw":
        result = withdraw_creator_submission(
            receipt_id=args.receipt_id,
            recorded_at=datetime.fromisoformat(args.recorded_at),
            previous_receipt=load_creator_receipt(args.previous_receipt),
            candidate_dir=args.candidate,
            actor_id=args.actor_id,
            reason=args.reason,
        )
        write_creator_receipt(args.output, result)
    elif args.command == "verify":
        result = load_creator_receipt(args.receipt)
    else:
        result = reconcile_royalties(
            receipt=load_creator_receipt(args.receipt),
            statement_id=args.statement_id,
            currency=args.currency,
            royalty_pool_minor=args.royalty_pool_minor,
        )
    print(canonical_creator_pipeline_json(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
