#!/bin/bash
# Checks on the built Chrome, run by package-app.sh with the checked-out app (files/, metadata).
#  - the launcher chrome.sh ends with is there, and runs Chrome through zypak
#  - chrome.sh still reads policy where `flatpak run` binds it (packages/specs/oculus-flatpak), and goes on when it can't
#    link this computer's policies into the read-only bind
set -euo pipefail
app=${1:?usage: com.google.Chrome.sh <checked-out app>}
[ -x "$app/files/bin/cobalt" ] || { echo "missing: /app/bin/cobalt" >&2; exit 1; }
# Without this Chrome aborts at start: its own sandbox helper can't work inside Flatpak
grep -qx 'Enabled=true' "$app/files/etc/cobalt.ini" || { echo "cobalt is not told to use zypak" >&2; exit 1; }
for line in 'policy_root=/etc/opt/chrome/policies' 'exec cobalt "$@"'; do
    grep -qxF "$line" "$app/files/bin/chrome" || { echo "chrome.sh changed, no line: $line" >&2; exit 1; }
done
if grep -qE '^set -[a-z]*e' "$app/files/bin/chrome"; then
    echo "chrome.sh now stops on errors: a policy it can't link would keep Chrome from starting" >&2
    exit 1
fi
