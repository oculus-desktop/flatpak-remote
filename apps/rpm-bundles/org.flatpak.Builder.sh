#!/bin/bash
# Install the RPMs of org.flatpak.Builder.txt into /app (run by flatpak-builder, with the RPMs in the current directory).
set -euo pipefail

mkdir -p root
for rpm in *.x86_64.rpm *.noarch.rpm; do
    [ -e "$rpm" ] || continue
    bsdtar -xf "$rpm" -C root
done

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
