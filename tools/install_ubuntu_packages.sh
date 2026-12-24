#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Install Ubuntu packages on a hosted runner
#
# Usage: sudo bash tools/install_ubuntu_packages.sh [--limit SECONDS] PACKAGE...
#
# A hosted runner asks the mirror of its region first and the main archive only when that mirror
# refuses. The mirror sometimes answers so slowly that a job reaches its own time limit. The
# download therefore gets a limit (180 seconds; most take 20). After it, the first mirror leaves
# the runner's list and the main archive delivers what is missing.
set -euo pipefail

limit=180
if [[ ${1:-} == --limit ]]; then
  limit=${2:?--limit needs a number of seconds}
  shift 2
fi
[[ $# -gt 0 ]] || { echo "usage: install_ubuntu_packages.sh [--limit SECONDS] PACKAGE..." >&2; exit 2; }

eval "$(apt-config shell etc Dir::Etc/d)"
mirrors=${etc:?}/apt-mirrors.txt

# The runner's Microsoft package source is unused here and has refused requests (HTTP 403),
# which fails the update.
find "$etc/sources.list.d" -type f -exec grep -q packages.microsoft.com {} \; -delete

fetch() {
  timeout "$1" apt-get update -qq &&
    timeout "$1" apt-get install --yes --no-install-recommends --download-only "${@:2}"
}

if ! fetch "$limit" "$@"; then
  echo "install_ubuntu_packages: no complete download within $limit s; going on without the first mirror" >&2
  if [[ -f $mirrors ]]; then sed -i 1d "$mirrors"; fi
  fetch 900 "$@"
fi
apt-get install --yes --no-install-recommends --no-download "$@"
