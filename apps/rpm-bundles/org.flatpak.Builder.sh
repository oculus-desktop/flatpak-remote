#!/bin/bash
# Install the RPMs of org.flatpak.Builder.txt into /app (run by flatpak-builder, with the RPMs in the current directory).
set -euo pipefail

# Run as root (as CI does), bsdtar restores each file's owner and mode, and fails on setgid files when it cannot set the group.
# Neither belongs in /app: files are owned by whoever builds, and setuid or setgid bits are dropped
TAR_FLAGS=(--no-same-owner --no-same-permissions)

mkdir -p root
for rpm in *.x86_64.rpm *.noarch.rpm; do
    [ -e "$rpm" ] || continue
    bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C root
done

find root -perm /6000 -exec chmod ug-s {} +

mkdir -p /app/bin /app/lib /app/libexec /app/share
cp -a root/usr/bin/. /app/bin/
cp -a root/usr/lib64/. /app/lib/
cp -a root/usr/libexec/flatpak-validate-icon /app/libexec/
if [ -d root/usr/share/flatpak ]; then cp -a root/usr/share/flatpak /app/share/; fi
for program in flatpak-builder flatpak ostree; do
    test -x "/app/bin/$program"
    # A library neither bundled here nor in the SDK would only show when someone runs it
    if LD_LIBRARY_PATH=/app/lib ldd "/app/bin/$program" | grep 'not found'; then
        echo "missing libraries for $program: add their packages to org.flatpak.Builder.txt" >&2
        exit 1
    fi
done
