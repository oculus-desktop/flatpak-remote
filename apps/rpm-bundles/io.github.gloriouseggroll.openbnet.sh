#!/bin/bash
# Unpack the RPMs of io.github.gloriouseggroll.openbnet.txt (run by flatpak-builder, with the RPMs in the current directory).
# Everything goes under /app/mingw, which the manifest removes: MinGW's GCC finds its own files relative to itself.
set -euo pipefail
# Files are owned by whoever builds, and setuid or setgid bits are dropped (as CI, running as root, would otherwise keep them)
TAR_FLAGS=(--no-same-owner --no-same-permissions)
mkdir -p /app/mingw
for rpm in *.x86_64.rpm *.noarch.rpm; do
    [ -e "$rpm" ] || continue
    bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C /app/mingw
done
find /app/mingw -perm /6000 -exec chmod ug-s {} +
