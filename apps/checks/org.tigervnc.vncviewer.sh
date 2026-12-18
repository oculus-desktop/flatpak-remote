#!/bin/bash
# Checks on the built TigerVNC, run by package-app.sh with the checked-out app (files/, metadata).
#  - the viewer, its launcher and its AppStream data are there, with the FLTK libraries it links to
set -euo pipefail
app=${1:?usage: org.tigervnc.vncviewer.sh <checked-out app>}
[ -x "$app/files/bin/vncviewer" ] || { echo "missing: /app/bin/vncviewer" >&2; exit 1; }
for file in lib/libfltk.so.1.3 lib/libfltk_images.so.1.3 \
    share/applications/org.tigervnc.vncviewer.desktop share/metainfo/org.tigervnc.vncviewer.metainfo.xml; do
    [ -s "$app/files/$file" ] || { echo "missing: /app/$file" >&2; exit 1; }
done
