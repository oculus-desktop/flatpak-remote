#!/bin/bash
# Checks on the built Zoom, run by package-app.sh with the checked-out app (files/, metadata).
#  - apply_extra still puts the zypak wrapper in front of ZoomWebviewHost, and the wrapper is there
set -euo pipefail
app=${1:?usage: us.zoom.Zoom.sh <checked-out app>}
grep -qF 'cp /app/bin/zoom-wrapper.sh /app/extra/zoom/ZoomWebviewHost' "$app/files/bin/apply_extra" \
    || { echo "apply_extra no longer installs zoom-wrapper.sh as ZoomWebviewHost" >&2; exit 1; }
for file in bin/zoom bin/zoom-wrapper.sh; do
    [ -s "$app/files/$file" ] || { echo "missing: /app/$file" >&2; exit 1; }
done
grep -q 'zypak-wrapper' "$app/files/bin/zoom-wrapper.sh" || { echo "zoom-wrapper.sh no longer uses zypak-wrapper" >&2; exit 1; }
