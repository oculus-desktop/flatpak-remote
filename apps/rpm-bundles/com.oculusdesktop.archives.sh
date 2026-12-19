#!/bin/bash
# Install the RPMs of com.oculusdesktop.archives.txt into /app (run by flatpak-builder, with the RPMs in the current directory).
set -euo pipefail

# Run as root (as CI does), bsdtar restores each file's owner and mode; neither belongs in /app
TAR_FLAGS=(--no-same-owner --no-same-permissions)

mkdir -p root
for rpm in *.x86_64.rpm *.noarch.rpm; do
    [ -e "$rpm" ] || continue
    bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C root
done

find root -perm /6000 -exec chmod ug-s {} +

mkdir -p /app/bin /app/lib
cp -a root/usr/bin/. /app/bin/
if [ -d root/usr/lib64 ]; then cp -a root/usr/lib64/. /app/lib/; fi
for program in 7zz unar lsar brotli lzop; do
    test -x "/app/bin/$program"
done
# A library neither bundled here nor in the runtime would only show when someone opens such an archive
for program in /app/bin/unar /app/bin/lsar /app/bin/brotli /app/bin/lzop /app/bin/7zz; do
    if LD_LIBRARY_PATH=/app/lib ldd "$program" | grep 'not found'; then
        echo "missing libraries for $program: add their packages to com.oculusdesktop.archives.txt" >&2
        exit 1
    fi
done
