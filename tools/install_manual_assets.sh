#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Put the pinned formula renderer beside the manual
#
# Usage: install_manual_assets.sh [DIRECTORY]
# The manual is served from fluctara.com, so its pages may not load a script from another
# host. MathJax is fetched once per build, checked against its published digest and served
# with the manual. DIRECTORY defaults to docs/manual/assets/mathjax, which Git ignores.
set -euo pipefail

dest=${1:-docs/manual/assets/mathjax}
archive=mathjax-3.2.2.tgz
digest=06df9249553c7811b6ef30a155ec0e89c62ced7b1db78d2a9b8f94a47c97ee4d3f3bd36588f73ec7bee4d7f144b0fb2328f64626fb5164cd6f3be81e5b43a11b

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
curl --fail --silent --show-error --location --retry 3 -o "$scratch/$archive" \
    "https://registry.npmjs.org/mathjax/-/$archive"
printf '%s  %s\n' "$digest" "$scratch/$archive" | sha512sum -c -
tar -xzf "$scratch/$archive" -C "$scratch" package/es5/tex-svg.js package/LICENSE
mkdir -p -- "$dest"
install -m 0644 "$scratch/package/es5/tex-svg.js" "$dest/tex-svg.js"
install -m 0644 "$scratch/package/LICENSE" "$dest/LICENSE.txt"
