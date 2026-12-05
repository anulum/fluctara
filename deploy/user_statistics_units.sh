# shellcheck shell=bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — systemd units for the daily aggregate user statistics snapshot
#
# Sourced by deploy/setup.sh (fresh host) and deploy/update.sh (existing host), so both
# install the same units. The service writes one row of counts per UTC day to app.db;
# it reads the auth and billing stores read-only and prints counts only.

# Write the snapshot service and its daily timer.
#
# Arguments:
#   $1  systemd unit directory
#   $2  application directory (holds .venv)
#   $3  environment file
#   $4  data directory (the SQLite stores)
write_user_statistics_units() {
  cat > "$1/fluctara-user-statistics.service" <<USERSTATSSVCEOF
[Unit]
Description=Fluctara daily aggregate user statistics snapshot
After=network.target fluctara.service

[Service]
Type=oneshot
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=$2
EnvironmentFile=$3
ExecStart=$2/.venv/bin/fluctara ops user-statistics-snapshot
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadOnlyPaths=$2
ReadWritePaths=$4
USERSTATSSVCEOF

  cat > "$1/fluctara-user-statistics.timer" <<USERSTATSTIMEREOF
[Unit]
Description=Record the Fluctara aggregate user statistics once a day

[Timer]
OnCalendar=*-*-* 00:15:00 UTC
Persistent=true
AccuracySec=1min

[Install]
WantedBy=timers.target
USERSTATSTIMEREOF
}
