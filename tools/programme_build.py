# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Build CLI
"""Build, verify or project one content-addressed programme candidate."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from fluctara.claims.store import ClaimLifecycleStore
from fluctara.config import claim_lifecycle_db_path
from fluctara.contracts.programme_passport import (
    BuildGateResult,
    ProgrammePassportV1,
    canonical_programme_build_json,
)
from fluctara.programmes.authenticity import (
    canonical_authenticity_json,
    issue_authenticity_reference,
    verify_programme_audio,
)
from fluctara.programmes.build import build_programme_candidate, load_programme_candidate
from fluctara.programmes.youtube_preview import (
    build_youtube_preview_package,
    canonical_youtube_preview_json,
    load_youtube_preview_package,
)


def _json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def _passport(path: Path) -> ProgrammePassportV1:
    return ProgrammePassportV1.model_validate(_json_object(path))


def _gates(path: Path) -> tuple[BuildGateResult, ...]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError("gate results must be a JSON array")
    return tuple(BuildGateResult.model_validate(item) for item in value)


def main(argv: list[str] | None = None) -> int:
    """Run the offline programme-build lifecycle."""

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--build-id", required=True)
    build.add_argument("--built-at", required=True)
    build.add_argument("--passport", type=Path, required=True)
    build.add_argument("--primary-root", type=Path, required=True)
    build.add_argument("--confirmation-root", type=Path)
    build.add_argument("--release-root", type=Path, required=True)
    build.add_argument("--gates", type=Path, required=True)
    build.add_argument("--output-root", type=Path, required=True)
    build.add_argument("--previous-build-manifest-sha256")
    build.add_argument("--claim-lifecycle-db", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("--candidate", type=Path, required=True)
    project = commands.add_parser("project-public")
    project.add_argument("--candidate", type=Path, required=True)
    package_youtube = commands.add_parser("package-youtube")
    package_youtube.add_argument("--package-id", required=True)
    package_youtube.add_argument("--candidate", type=Path, required=True)
    package_youtube.add_argument("--upload-asset-id", required=True)
    package_youtube.add_argument("--output-root", type=Path, required=True)
    verify_youtube = commands.add_parser("verify-youtube-package")
    verify_youtube.add_argument("--package", type=Path, required=True)
    issue_authenticity = commands.add_parser("issue-authenticity-reference")
    issue_authenticity.add_argument("--candidate", type=Path, required=True)
    issue_authenticity.add_argument("--asset-id", required=True)
    verify_authenticity = commands.add_parser("verify-authenticity")
    verify_authenticity.add_argument("--reference", type=Path, required=True)
    verify_authenticity.add_argument("--audio", type=Path, required=True)
    verify_authenticity.add_argument("--revocations", type=Path)
    args = parser.parse_args(argv)

    if args.command == "build":
        claim_store = ClaimLifecycleStore(args.claim_lifecycle_db or claim_lifecycle_db_path())
        try:
            candidate = build_programme_candidate(
                build_id=args.build_id,
                built_at=datetime.fromisoformat(args.built_at),
                passport=_passport(args.passport),
                primary_root=args.primary_root,
                confirmation_root=args.confirmation_root,
                release_root=args.release_root,
                gate_results=_gates(args.gates),
                output_root=args.output_root,
                previous_build_manifest_sha256=args.previous_build_manifest_sha256,
                claim_authority=claim_store,
            )
        finally:
            claim_store.close()
        result = load_programme_candidate(candidate)
        print(canonical_programme_build_json(result))
    elif args.command == "verify":
        result = load_programme_candidate(args.candidate)
        print(canonical_programme_build_json(result))
    elif args.command == "project-public":
        result = load_programme_candidate(args.candidate)
        print(canonical_programme_build_json(result.public_projection))
    elif args.command == "package-youtube":
        package = build_youtube_preview_package(
            package_id=args.package_id,
            candidate_dir=args.candidate,
            upload_asset_id=args.upload_asset_id,
            output_root=args.output_root,
        )
        print(canonical_youtube_preview_json(load_youtube_preview_package(package)))
    elif args.command == "verify-youtube-package":
        preview_result = load_youtube_preview_package(args.package)
        print(canonical_youtube_preview_json(preview_result))
    elif args.command == "issue-authenticity-reference":
        authenticity = issue_authenticity_reference(args.candidate, args.asset_id)
        print(canonical_authenticity_json(authenticity))
    else:
        revocations = None if args.revocations is None else _json_object(args.revocations)
        authenticity = verify_programme_audio(_json_object(args.reference), args.audio, revocations)
        print(canonical_authenticity_json(authenticity))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
