#!/bin/bash
# Checks on the built Nexus Launcher, run by package-app.sh with the checked-out app (files/, metadata).
#  - the launcher, the backend it uses and the sign-in window are there
set -euo pipefail
app=${1:?usage: org.xodusgaming.nexus.sh <checked-out app>}

for program in bin/nexus-launcher bin/nexus-signin usr/bin/nexus \
    libexec/nexus-backend/xodus-cli libexec/nexus-backend/xodus-service; do
    if [ ! -x "$app/files/$program" ]; then
        echo "missing or not executable: /app/$program" >&2
        exit 1
    fi
done
if [ ! -s "$app/files/etc/ld.so.conf" ]; then
    echo "missing: /app/etc/ld.so.conf" >&2
    exit 1
fi
