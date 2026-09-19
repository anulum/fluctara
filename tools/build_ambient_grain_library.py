# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Grain library build command
"""Build a pinned grain library from a reviewed curation document."""

from __future__ import annotations

import argparse
from pathlib import Path

from fluctara.audio.ambient_grain_build import GrainBuildError, build_library, read_curation
from fluctara.audio.ambient_grains import GrainLibraryError


def main() -> int:
    """Read a curation document and write the library it describes.

    Returns
    -------
    int
        Zero once the library is written. A refusal exits through
        `argparse`'s own error path instead, so a build never leaves a
        half-written directory behind a zero status.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--curation", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists; a library is immutable")
    try:
        curation = read_curation(args.curation)
        library = build_library(curation, args.output)
    except (GrainBuildError, GrainLibraryError) as error:
        parser.error(f"library not built: {error}")
    print(
        f"{library.library_id} {library.library_version} "
        f"{len(library.clips)} clips "
        f"{library.duration_seconds():.2f}s "
        f"{library.samples_sha256}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
