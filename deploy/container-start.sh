#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Container start: migrate, then serve
#
# Like deploy/setup.sh and deploy/update.sh, bring the ORM database to the current
# schema before the service starts; a failed migration stops the container. Idle
# connections stay open longer than a proxy with a limit of 2 minutes keeps them.
set -eu
cd /app
alembic upgrade head
exec uvicorn fluctara.server:create_app --factory --host 0.0.0.0 --port 8000 \
    --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1,::1}" \
    --timeout-keep-alive 130
