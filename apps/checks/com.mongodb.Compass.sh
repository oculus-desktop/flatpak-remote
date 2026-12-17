#!/bin/bash
# Checks on the built Compass, run by package-app.sh with the checked-out app (files/, metadata).
#  - the launcher still runs Compass through zypak (the Platform's: retarget-manifest.py drops the Electron BaseApp that had it)
#  - the program Flathub unpacks into /app/main is there
set -euo pipefail
app=${1:?usage: com.mongodb.Compass.sh <checked-out app>}
grep -qxF "zypak-wrapper '/app/main/MongoDB Compass' \"\$@\"" "$app/files/bin/run.sh" \
    || { echo "run.sh no longer runs Compass through zypak-wrapper" >&2; exit 1; }
[ -x "$app/files/main/MongoDB Compass" ] || { echo "missing: /app/main/MongoDB Compass" >&2; exit 1; }
