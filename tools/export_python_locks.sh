#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Keep PEP 751 CI profiles aligned with the hash-locked requirements
set -euo pipefail

case "${1:-}" in
  --check|--write) ;;
  *) printf 'Usage: bash %s {--check|--write}\n' "$0" >&2; exit 2 ;;
esac

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
status=0

while read -r patch destination; do
  minor=${patch%.*}
  uv pip compile --quiet --format pylock.toml --no-header --no-annotate \
    --python-version "$patch" --python-platform x86_64-manylinux_2_28 \
    "requirements-ci-py$minor.txt" --output-file "$temporary/pylock.toml"
  marker="implementation_name == 'cpython' and python_version == '$minor' and sys_platform == 'linux' and platform_machine == 'x86_64'"
  sed "/^requires-python =/a environments = [\"$marker\"]" \
    "$temporary/pylock.toml" |
    "${TAPLO_BIN:-taplo}" fmt --config .taplo.toml - > "$temporary/$destination.generated"
  rm -- "$temporary/pylock.toml"

  if [[ $1 == --write ]]; then
    cp -- "$temporary/$destination.generated" "$destination"
  elif ! cmp -s -- "$temporary/$destination.generated" "$destination"; then
    printf '%s differs from the generated profile for Python %s\n' "$destination" "$patch" >&2
    status=1
  fi
done <<'PROFILES'
3.11.18 pylock.ci-py311.toml
3.12.16 pylock.toml
3.13.18 pylock.ci-py313.toml
3.14.10 pylock.ci-py314.toml
3.15.2 pylock.ci-py315.toml
PROFILES

exit "$status"
