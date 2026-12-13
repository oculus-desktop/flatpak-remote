#!/bin/bash
# Install the RPMs of org.xodusgaming.nexus.txt into /app (run by flatpak-builder, with the RPMs in the current directory).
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

mkdir -p /app/bin /app/lib/systemd
# Only busctl out of systemd, with the private library it needs
cp -a root/usr/bin/busctl /app/bin/
cp -a root/usr/lib64/systemd/libsystemd-shared-*.so /app/lib/systemd/
rm -rf root/usr/lib64/systemd
for entry in root/usr/lib64/*; do cp -a "$entry" /app/lib/; done

# A library neither bundled here nor in the runtime would only show when the launcher runs it
if LD_LIBRARY_PATH=/app/lib:/app/lib/systemd ldd /app/bin/busctl | grep 'not found'; then
    echo "missing libraries for busctl: add their packages to org.xodusgaming.nexus.txt" >&2
    exit 1
fi
