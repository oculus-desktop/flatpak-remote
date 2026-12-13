#!/bin/bash
# Checks on the built Nexus Launcher, run by package-app.sh with the checked-out app (files/, metadata).
#  - the launcher and the backend it uses are there; the launcher finds the backend through bundled.json
set -euo pipefail
app=${1:?usage: org.xodusgaming.nexus.sh <checked-out app>}

for program in bin/nexus-launcher bin/zypak-wrapper bin/busctl nexus/xodus-nexus \
    libexec/nexus-backend/xodus-cli libexec/nexus-backend/xodus-service; do
    # A link (zypak-wrapper) points at its /app path, which only exists inside the sandbox
    if [ ! -x "$app/files/$program" ] && [ ! -L "$app/files/$program" ]; then
        echo "missing or not executable: /app/$program" >&2
        exit 1
    fi
done
for file in libexec/nexus-backend/bundled.json nexus/resources/app/dist/index.html \
    nexus/resources/app/dist-electron/main/index.js nexus/resources/overlay/xbox_guide.py etc/ld.so.conf; do
    if [ ! -s "$app/files/$file" ]; then
        echo "missing: /app/$file" >&2
        exit 1
    fi
done
