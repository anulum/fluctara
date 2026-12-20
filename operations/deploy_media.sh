#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Publish preview audio to the media host.
#
# The audio is not in the repository and is not served from Pages. It is a build
# output: tools/build_offer_previews.py renders it deterministically from the
# templates, measures the beat back out of every encoded file, and writes a
# manifest of digests. This script publishes those bytes and verifies that what
# the host serves is what was measured.
#
# The media lives OUTSIDE the frontend release directory on purpose. deploy.sh
# ships app.fluctara.com as timestamped releases with retention, so media placed
# inside one would be re-uploaded on every deploy and eventually swept by
# retention. It is served from its own location instead, which the web server
# maps under /media/ and which no application release touches.
set -euo pipefail

# Production host since 2026-11-16: the netcup VPS, where Caddy maps /media/
# under app.fluctara.com to /opt/fluctara-media.
HOST="${FLUCTARA_MEDIA_HOST:-root@62.83.128.131}"
SSH_KEY="${FLUCTARA_SSH_KEY:-$HOME/.ssh/anulum_netcup_vps1000_ed25519}"
TARGET="${FLUCTARA_MEDIA_DIR:-/opt/fluctara-media/preview}"
ORIGIN="${FLUCTARA_MEDIA_ORIGIN:-https://app.fluctara.com}"

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SOURCE="${REPO}/operations/media/preview"
MANIFEST="${REPO}/operations/catalogue/offer_previews.json"

SSH=(ssh -i "${SSH_KEY}" -o BatchMode=yes -o ConnectTimeout=15)

[[ -d "${SOURCE}" ]] || { echo "no staged media at ${SOURCE} — run python -m tools.build_offer_previews" >&2; exit 1; }
[[ -f "${MANIFEST}" ]] || { echo "no manifest at ${MANIFEST}" >&2; exit 1; }

echo "==> Verify the staged bytes against the manifest before anything is sent"
python3 - "${SOURCE}" "${MANIFEST}" <<'PY'
import hashlib, json, pathlib, sys
source, manifest = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
previews = json.loads(manifest.read_text(encoding="utf-8"))["previews"]
bad = 0
for entry in previews:
    name = entry["file"].rsplit("/", 1)[-1]
    path = source / name
    if not path.is_file():
        print(f"    MISSING: {name}", file=sys.stderr); bad += 1; continue
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != entry["sha256"]:
        print(f"    DIGEST MISMATCH: {name}", file=sys.stderr); bad += 1
    else:
        print(f"    ok: {name}")
raise SystemExit(1 if bad else 0)
PY

echo "==> Publish to ${HOST}:${TARGET}"
"${SSH[@]}" "${HOST}" "mkdir -p ${TARGET}"
rsync -av --delete -e "ssh -i ${SSH_KEY} -o BatchMode=yes" \
    "${SOURCE}/" "${HOST}:${TARGET}/"
"${SSH[@]}" "${HOST}" "chmod -R a+r ${TARGET} && find ${TARGET} -type d -exec chmod a+x {} +"

echo "==> Verify what the host actually serves"
failed=0
while read -r name; do
    url="${ORIGIN}/media/preview/${name}"
    code="$(curl -so /dev/null -w '%{http_code}' "${url}")"
    cors="$(curl -sI -H 'Origin: https://fluctara.com' "${url}" | grep -ci '^access-control-allow-origin' || true)"
    if [[ "${code}" != "200" ]]; then
        echo "    HTTP ${code}: ${url}" >&2; failed=1
    elif [[ "${cors}" == "0" ]]; then
        # Without this header the excerpt still plays and every visualisation
        # goes flat, because a cross-origin media element taints the Web Audio
        # node the analysers read from. Silent, and worse than a failure.
        echo "    NO CORS HEADER: ${url} — the analysers will read silence" >&2; failed=1
    else
        echo "    ok: ${name}"
    fi
done < <(ls -1 "${SOURCE}")
exit "${failed}"
