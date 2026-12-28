#!/bin/bash
# Install the RPMs of io.github.jhaygood86.lookout.txt into /app (run by flatpak-builder, with the RPMs in the current
# directory). git finds its helpers and templates through the manifest's GIT_EXEC_PATH and GIT_TEMPLATE_DIR.
set -euo pipefail

# Run as root (as CI does), bsdtar restores each file's owner and mode; neither belongs in /app
TAR_FLAGS=(--no-same-owner --no-same-permissions)

mkdir -p root
for rpm in *.x86_64.rpm *.noarch.rpm; do
    [ -e "$rpm" ] || continue
    bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C root
done

find root -perm /6000 -exec chmod ug-s {} +

mkdir -p /app/bin /app/lib /app/libexec /app/share
cp -a root/usr/bin/. /app/bin/
cp -a root/usr/libexec/git-core /app/libexec/
cp -a root/usr/share/git-core /app/share/
if [ -d root/usr/lib64 ]; then cp -a root/usr/lib64/. /app/lib/; fi

# A library neither bundled here nor in the runtime would only show at the first check out
for program in /app/bin/git /app/libexec/git-core/git-remote-http; do
    test -x "$program"
    if LD_LIBRARY_PATH=/app/lib ldd "$program" | grep 'not found'; then
        echo "missing libraries for $program: add their packages to io.github.jhaygood86.lookout.txt" >&2
        exit 1
    fi
done
