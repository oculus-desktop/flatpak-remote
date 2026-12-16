#!/bin/bash
# Checks on the built Slack, run by package-app.sh with the checked-out app (files/, metadata).
#  - apply_extra still calls the desktop-name tool in the one way our stand-in takes, and the stand-in is there
set -euo pipefail
app=${1:?usage: com.slack.Slack.sh <checked-out app>}
call='patch-electron-desktop-filename --desktop-filename com.slack.Slack --skip-integrity-check resources/app.asar'
grep -qxF "$call" "$app/files/bin/apply_extra" || { echo "apply_extra no longer runs: $call" >&2; exit 1; }
for file in bin/patch-electron-desktop-filename libexec/oculus-set-desktop-name.py; do
    [ -s "$app/files/$file" ] || { echo "missing: /app/$file" >&2; exit 1; }
done
