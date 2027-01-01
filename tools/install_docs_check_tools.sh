#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Install the pinned Linux documentation check tools

set -euo pipefail

dest=${1:?Supply the destination directory for the documentation tools}
mkdir -p "$dest"
dest=$(cd "$dest" && pwd)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

cd "$scratch"
lychee_archive="lychee-x86_64-unknown-linux-gnu.tar.gz"
vale_archive="vale_3.34.0_Linux_64-bit.tar.gz"
axe_archive="axe-core-4.14.1.tgz"
curl --fail --silent --show-error --location --retry 3 -O \
    "https://github.com/lycheeverse/lychee/releases/download/lychee-v0.25.0/$lychee_archive"
curl --fail --silent --show-error --location --retry 3 -O \
    "https://github.com/vale-cli/vale/releases/download/v3.34.0/$vale_archive"
curl --fail --silent --show-error --location --retry 3 -O \
    "https://registry.npmjs.org/axe-core/-/$axe_archive"

sha256sum -c <<CHECKSUMS
740b9737c542a8fb3f78e1c56542b72963b510c7183c2af15730d6f050d6481f  $lychee_archive
1d87129c8880debaef220c3df3262a9f587830669a65d5adca6b9d790d6be708  $vale_archive
CHECKSUMS
printf '%s  %s\n' \
    '1477dafa598d8d065f273d6af302aa203c02e83131707b7fa648cd41bd3d6b734f8c22a0dab86ee6a6f64b8afbe804b214d36db85a2826965edfb3a0b9d546b5' \
    "$axe_archive" | sha512sum -c

tar -xOzf "$lychee_archive" lychee-x86_64-unknown-linux-gnu/lychee > lychee
tar -xzf "$vale_archive" vale
tar -xOzf "$axe_archive" package/axe.min.js > axe.min.js
install -m 0755 lychee vale "$dest"
install -m 0644 axe.min.js "$dest"
