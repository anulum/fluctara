# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-repository shared seven-class evidence contract verifier
"""Verify exact parity between backend policy, schemas/evidence-contract.json, and app config."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

_BACKEND_CONTRACT_REL = Path("schemas/evidence-contract.json")
_APP_CONTRACT_REL = Path("config/evidence-contract.json")
_APP_PILL_REL = Path("src/components/EvidencePill.tsx")
_DEFAULT_SIBLING_APP = Path("..") / "fluctara-app"


CANONICAL_EVIDENCE_CONTRACT_SHA256 = (
    "6ec8f2c8de703665884f959b41b510f788bcff433414939cfa9c0e67e0158f4a"
)


def live_evidence_contract() -> dict[str, Any]:
    """Return the live backend contract, importing it from this checkout's ``src`` tree.

    The verifier also runs as a plain script, from the backend root or when the sibling
    ``fluctara-app`` checkout spawns it with no package installed. The ``src`` directory of
    the checkout that holds this file is therefore moved to the front of ``sys.path``, even
    when another checkout's ``src`` is already listed ahead of it, before the policy module
    is imported. The contract is then always read from the checkout being verified.

    Returns
    -------
    dict[str, Any]
        The canonical seven-class contract from ``fluctara.claims.policy``.
    """
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    sys.path[:] = [src_dir, *(entry for entry in sys.path if entry != src_dir)]
    from fluctara.claims.policy import evidence_contract_table

    return evidence_contract_table()


def canonical_contract_sha256(contract: dict[str, Any]) -> str:
    """Compute the deterministic canonical JSON SHA-256 digest for one contract object."""
    payload = json.dumps(
        contract,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _load_json(path: Path) -> dict[str, Any]:
    """Load and parse one strict JSON object file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def verify_evidence_contract(
    repo_root: Path,
    app_root: Path | None = None,
) -> list[str]:
    """Compare live backend policy against committed backend and optional app JSON contracts.

    Parameters
    ----------
    repo_root : Path
        Root directory of the ``FLUCTARA`` backend repository.
    app_root : Path | None, default None
        Optional root directory of the ``fluctara-app`` frontend repository.

    Returns
    -------
    list[str]
        Human-readable mismatch descriptions; empty when every contract copy matches.
    """
    errors: list[str] = []
    live = live_evidence_contract()
    backend_file = repo_root / _BACKEND_CONTRACT_REL
    live_digest = canonical_contract_sha256(live)
    if live_digest != CANONICAL_EVIDENCE_CONTRACT_SHA256:
        errors.append(
            "fluctara.claims.policy.evidence_contract_table() canonical contract digest mismatch "
            f"(got {live_digest}, pinned {CANONICAL_EVIDENCE_CONTRACT_SHA256})"
        )
    if not backend_file.is_file():
        errors.append(f"Missing backend evidence contract: {backend_file}")
    else:
        committed = _load_json(backend_file)
        if committed != live:
            errors.append(
                f"{backend_file} drifted from fluctara.claims.policy.evidence_contract_table()"
            )
        committed_digest = canonical_contract_sha256(committed)
        if committed_digest != CANONICAL_EVIDENCE_CONTRACT_SHA256:
            errors.append(
                f"{backend_file} canonical contract digest mismatch "
                f"(got {committed_digest}, pinned {CANONICAL_EVIDENCE_CONTRACT_SHA256})"
            )

    if app_root is not None:
        app_file = app_root / _APP_CONTRACT_REL
        if not app_file.is_file():
            errors.append(f"Missing app evidence contract: {app_file}")
        else:
            app_committed = _load_json(app_file)
            if app_committed != live:
                errors.append(f"{app_file} drifted from backend seven-class evidence contract")
        pill_file = app_root / _APP_PILL_REL
        if pill_file.is_file():
            pill_src = pill_file.read_text(encoding="utf-8")
            if "evidence-contract.json" not in pill_src:
                errors.append(f"{pill_file} must bind directly to config/evidence-contract.json")
    return errors


def _resolve_app_root(repo_root: Path, explicit_app: Path | None, require_app: bool) -> Path | None:
    """Resolve explicit or sibling ``fluctara-app`` checkout for cross-repo verification."""
    if explicit_app is not None:
        return explicit_app
    sibling = (repo_root / _DEFAULT_SIBLING_APP).resolve()
    if (sibling / _APP_CONTRACT_REL).is_file():
        return sibling
    if require_app:
        return sibling
    return None


def main(argv: list[str] | None = None) -> int:
    """CLI entry point returning 0 on exact parity and 1 on any contract drift."""
    parser = argparse.ArgumentParser(
        description="Verify backend and frontend seven-class evidence contract parity."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Backend FLUCTARA repository root.",
    )
    parser.add_argument(
        "--app",
        type=Path,
        default=None,
        help="Optional fluctara-app repository root for cross-repository verification.",
    )
    parser.add_argument(
        "--require-app",
        action="store_true",
        help="Fail closed when the sibling fluctara-app repository is absent.",
    )
    args = parser.parse_args(argv)
    resolved_app = _resolve_app_root(args.repo_root, args.app, args.require_app)
    errors = verify_evidence_contract(args.repo_root, resolved_app)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    backend_rel = args.repo_root / _BACKEND_CONTRACT_REL
    if resolved_app is not None:
        print(
            f"PASS: evidence contract matches live policy, {backend_rel} "
            f"and {resolved_app / _APP_CONTRACT_REL}"
        )
    else:
        print(
            f"PASS: evidence contract matches live policy and {backend_rel} "
            "(sibling fluctara-app absent)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
