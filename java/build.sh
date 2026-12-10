#!/bin/bash
# Build com.oculusdesktop.Platform.Java: Eclipse Temurin 8, 17, 21 and 25 JREs from Adoptium's Fedora RPMs.
#
# Tree (an app mounts the extension at, say, /app/java):
#   lib/jvm/temurin-<N>/    each JRE, as the RPM installs it under /usr/lib/jvm/java-<N>-temurin-jre
#   lib/jvm/default         -> temurin-21 (the default JAVA_HOME)
#   bin/java, keytool ...   -> the default JRE
# so JAVA_HOME=/app/java/lib/jvm/temurin-21, or any other N for a game that needs it.
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm, python3, curl, gnupg2:
#   build.sh <lock-dir> <out-dir.oci>
# <lock-dir> is from: scripts/resolve-extension.sh java <lock-dir>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ext_root=$(cd "$here/.." && pwd)
. "$ext_root/config.env"
. "$ext_root/scripts/extension-lib.sh"
. "$here/repo.sh"      # trusts only the pinned Adoptium key
lockdir=${1:?usage: build.sh <lock-dir> <out-dir.oci>}
out=${2:?usage: build.sh <lock-dir> <out-dir.oci>}
default=21

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT
unpack_locks "$work" "$lockdir/lock.json"

tree="$work/tree"
mkdir -p "$tree/lib/jvm" "$tree/bin"
for jre in "$work"/root64/usr/lib/jvm/java-*-temurin-jre; do
    n=$(basename "$jre" | sed -E 's/^java-([0-9]+)-temurin-jre$/\1/')
    mv "$jre" "$tree/lib/jvm/temurin-$n"
    # Manual pages mean nothing in a sandbox
    rm -rf "$tree/lib/jvm/temurin-$n/man"
done
[ -d "$tree/lib/jvm/temurin-$default" ] || { echo "no Temurin $default in the lock" >&2; exit 1; }
ln -s "temurin-$default" "$tree/lib/jvm/default"
for tool in "$tree/lib/jvm/temurin-$default"/bin/*; do
    ln -s "../lib/jvm/temurin-$default/bin/$(basename "$tool")" "$tree/bin/$(basename "$tool")"
done

# Every JRE must start; and its CA store (a link to the system's /etc/pki/java/cacerts) is the Platform's job
for jre in "$tree"/lib/jvm/temurin-*; do
    "$jre/bin/java" -version 2>&1 | head -1
done
# Links that point at an installed path must not (cacerts is the one expected exception)
bad=$(find "$tree" -type l -lname '/*' ! -name cacerts)
[ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }

finish_extension "$tree" com.oculusdesktop.Platform.Java "$out"
