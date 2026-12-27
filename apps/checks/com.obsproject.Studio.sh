#!/bin/bash
# Checks on the built OBS, run by package-app.sh with the checked-out app (files/, metadata).
#  - OBS, its launcher, the browser source and game capture are there
#  - nothing patent-encumbered is: no x264, x265 or FFmpeg of its own (Extra Codecs adds what the user installs)
#  - no CEF or Qt of its own: both come from the extensions
set -euo pipefail
app=${1:?usage: com.obsproject.Studio.sh <checked-out app>}
# OBS's own plugins are in obs-modules/core since OBS 33; obs-vkcapture still installs to obs-plugins
core=lib/obs-modules/core
for file in bin/obs bin/obs-bin "$core/obs-browser.so" "$core/obs-browser-page" "$core/linux-pipewire.so" \
    "$core/obs-ffmpeg.so" lib/obs-plugins/linux-vkcapture.so bin/obs-gamecapture; do
    [ -s "$app/files/$file" ] || { echo "missing: /app/$file" >&2; exit 1; }
done
grep -q 'zypak-wrapper /app/bin/obs-bin' "$app/files/bin/obs" || { echo "OBS does not start through zypak" >&2; exit 1; }
banned=$(find "$app/files" \( -name 'libx264*' -o -name 'libx265*' -o -name 'obs-x264.so' -o -name 'libavcodec.so*' \
    -o -name 'libcef.so' -o -name 'libQt6Core.so*' \) -print)
[ -z "$banned" ] || { echo "must not be in the app: $banned" >&2; exit 1; }
