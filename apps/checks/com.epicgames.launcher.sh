#!/bin/bash
# Checks on the built Epic Games Launcher, run by package-app.sh with the checked-out app (files/, metadata).
#  - the wrapper, the egl-umu scripts, apply_extra and the links to what it fills are there
#  - the shim runs umu and Proton from the shared extensions,
#  - nothing of Epic's is in the image, and the 32-bit libraries come from the extensions, not freedesktop's
set -euo pipefail
app=${1:?usage: com.epicgames.launcher.sh <checked-out app>}
files=$app/files
for file in bin/EpicGamesLauncher bin/apply_extra libexec/epic-games-launcher/umu-proton-shim \
        libexec/epic-games-launcher/umu-proton-hook libexec/epic-games-launcher/umu-proton-fetch; do
    [ -s "$files/$file" ] || { echo "missing: /app/$file" >&2; exit 1; }
done
for link in bin/egl-bin lib/epic-games-launcher; do
    [ "$(readlink "$files/$link")" = "../extra/${link/egl-bin/EpicGamesLauncher}" ] \
        || { echo "/app/$link no longer points into /app/extra" >&2; exit 1; }
done
grep -qx 'umu=/app/share/umu/umu-run' "$files/libexec/epic-games-launcher/umu-proton-shim" \
    || { echo "the shim no longer runs the shared umu" >&2; exit 1; }
grep -q 'umu-proton-hook --watch' "$files/bin/EpicGamesLauncher" || { echo "the wrapper no longer starts the hook" >&2; exit 1; }
grep -q 'liboculus-multiarch.so' "$files/bin/EpicGamesLauncher" || { echo "the wrapper no longer loads the audit library" >&2; exit 1; }
for lib in lib/liboculus-multiarch.so lib32/liboculus-multiarch.so; do
    [ -s "$files/$lib" ] || { echo "missing: /app/$lib" >&2; exit 1; }
done
if [ -e "$files/extra/bin/EpicGamesLauncher" ] || find "$files" -name '*.deb' | grep -q .; then
    echo "Epic's launcher is in the image: it is extra data" >&2
    exit 1
fi
stale=$( { grep -s 'x86_64-linux-gnu' "$app/metadata" || true; } )
if [ -n "$stale" ]; then
    printf 'freedesktop library paths remain:\n%s\n' "$stale" >&2
    exit 1
fi
