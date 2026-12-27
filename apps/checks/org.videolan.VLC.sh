#!/bin/bash
# Checks on the built VLC, run by package-app.sh with the checked-out app (files/, metadata).
#  - the player, its Qt window and its FFmpeg decoders are there
#  - nothing patent-encumbered is: no x264, x265, libdvdcss or FFmpeg of its own (Extra Codecs adds what the user installs)
set -euo pipefail
app=${1:?usage: org.videolan.VLC.sh <checked-out app>}
for file in bin/vlc bin/vlc.bin lib/vlc/plugins/gui/libqt_plugin.so lib/vlc/plugins/codec/libavcodec_plugin.so \
    share/applications/org.videolan.VLC.desktop; do
    [ -s "$app/files/$file" ] || { echo "missing: /app/$file" >&2; exit 1; }
done
banned=$(find "$app/files" \( -name 'libx264*' -o -name 'libx265*' -o -name 'libdvdcss*' -o -name 'libavcodec.so*' \
    -o -name 'libx264_plugin.so' -o -name 'libx265_plugin.so' \) -print)
[ -z "$banned" ] || { echo "must not be in the app: $banned" >&2; exit 1; }
