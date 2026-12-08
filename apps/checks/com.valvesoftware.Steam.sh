#!/bin/bash
# Checks on the built Steam, run by package-app.sh with the checked-out app (files/, metadata).
#  - every 32-bit binary finds its libraries in the app or the i386 extension ($I386_SONAMES, one name per line)
#  - nothing still points at freedesktop's x86_64 library directory, which the Fedora runtime does not have
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=${1:?usage: com.valvesoftware.Steam.sh <checked-out app>}
: "${I386_SONAMES:?the list of libraries in the i386 extension}"

python3 "$here/../../scripts/check-elf-deps.py" --elf32 "$app/files" --allow-list "$I386_SONAMES"

stale=$( { grep -s 'x86_64-linux-gnu' "$app/metadata" || true; grep -rIs 'x86_64-linux-gnu' "$app/files/etc" "$app/files/share/vulkan" || true; } )
if [ -n "$stale" ]; then
    printf 'freedesktop library paths remain:\n%s\n' "$stale" >&2
    exit 1
fi
