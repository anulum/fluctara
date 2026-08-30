#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local channel film builder
"""Build or verify exact unpublished Fluctara channel-film packages."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from fluctara.audiovisual import (
    app_trailer_profile,
    build_app_trailer,
    build_oscillator_film,
    four_oscillator_profile,
    verify_film_manifest,
)


def parser() -> argparse.ArgumentParser:
    """Return the channel-film command-line contract."""

    commands = argparse.ArgumentParser(description=__doc__)
    subcommands = commands.add_subparsers(dest="command", required=True)

    oscillator = subcommands.add_parser(
        "four-oscillators",
        help="build the lossless-first mathematical illustration",
    )
    _build_arguments(oscillator)

    trailer = subcommands.add_parser(
        "app-trailer",
        help="build the app-first 16:9 trailer or its distinct 9:16 cut",
    )
    _build_arguments(trailer)
    trailer.add_argument("--capture", type=Path, required=True)
    trailer.add_argument("--app-commit", required=True)
    trailer.add_argument("--vertical", action="store_true")

    verify = subcommands.add_parser(
        "verify",
        help="verify every hash and release boundary in an existing package",
    )
    verify.add_argument("--manifest", type=Path, required=True)
    return commands


def _build_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--output-root", type=Path, required=True)
    command.add_argument("--repository-root", type=Path, default=Path.cwd())
    command.add_argument("--repository-commit", required=True)
    command.add_argument("--release-date", required=True)
    command.add_argument("--ffmpeg", default="ffmpeg")
    command.add_argument(
        "--verification-profile",
        action="store_true",
        help="render two seconds at 160x90 or 90x160 and mark it not releasable",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Execute one complete local build or exact-package verification."""

    args = parser().parse_args(argv)
    if args.command == "verify":
        verified = verify_film_manifest(args.manifest)
        film = verified["film"]
        if not isinstance(film, dict) or not isinstance(film.get("slug"), str):
            raise ValueError("verified film object has no slug")
        print(f"verified {film['slug']}")
        return 0

    repository_root = args.repository_root.resolve()
    publication_state = (
        "verification_draft_not_releasable"
        if args.verification_profile
        else "offline_candidate_not_published"
    )
    if args.command == "four-oscillators":
        profile = (
            four_oscillator_profile(
                width=160,
                height=90,
                frame_rate=24,
                duration_s=2.0,
            )
            if args.verification_profile
            else four_oscillator_profile()
        )
        package = build_oscillator_film(
            args.output_root.resolve(),
            profile,
            repository_root=repository_root,
            repository_commit=args.repository_commit,
            release_date=args.release_date,
            ffmpeg=args.ffmpeg,
            publication_state=publication_state,
        )
    else:
        profile = (
            app_trailer_profile(
                vertical=args.vertical,
                frame_rate=24,
                duration_s=2.0,
            )
            if args.verification_profile
            else app_trailer_profile(vertical=args.vertical)
        )
        if args.verification_profile:
            profile = profile.__class__(
                slug=profile.slug,
                title=profile.title,
                status_label=profile.status_label,
                width=90 if args.vertical else 160,
                height=160 if args.vertical else 90,
                frame_rate=profile.frame_rate,
                duration_s=profile.duration_s,
                captions=profile.captions,
                vertical=profile.vertical,
            )
        package = build_app_trailer(
            args.output_root.resolve(),
            profile,
            args.capture.resolve(),
            repository_root=repository_root,
            repository_commit=args.repository_commit,
            app_commit=args.app_commit,
            release_date=args.release_date,
            ffmpeg=args.ffmpeg,
            publication_state=publication_state,
        )
    print(package)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
