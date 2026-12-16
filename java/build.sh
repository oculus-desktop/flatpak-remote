#!/bin/bash
# Build one com.oculusdesktop.Platform.Jre<N> or .Jdk<N> extension from Adoptium's Temurin RPMs.
#
# The extension's root is the Java home (bin/java, lib/, conf/ ...): an app mounts it where it wants its JAVA_HOME.
# A JDK is a whole Java home too, not an add-on to the JRE: Flatpak extensions can't have extensions of their own.
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm, python3, curl, gnupg2:
#   build.sh <lock-dir> <out-dir.oci>
# <lock-dir> is from: scripts/resolve-extension.sh <jre|jdk><N> <lock-dir>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ext_root=$(cd "$here/.." && pwd)
. "$ext_root/config.env"
. "$ext_root/scripts/extension-lib.sh"
. "$here/repo.sh"      # trusts only the pinned Adoptium key
lockdir=${1:?usage: build.sh <lock-dir> <out-dir.oci>}
out=${2:?usage: build.sh <lock-dir> <out-dir.oci>}

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT
unpack_locks "$work" "$lockdir/lock.json"

# /usr/lib/jvm/java-<N>-temurin-<jre|jdk>, as the RPM installs it
tree=
for home in "$work"/root64/usr/lib/jvm/java-*-temurin-*; do
    # (the RPMs also link temurin-<N>-jre/-jdk to it, but only in a scriptlet, which is not run here)
    [ -d "$home" ] && [ ! -L "$home" ] || continue
    [ -z "$tree" ] || { echo "more than one Java in the lock" >&2; exit 1; }
    tree=$home
done
[ -n "$tree" ] || { echo "no Temurin in the lock" >&2; exit 1; }
n=$(basename "$tree" | sed -E 's/^java-([0-9]+)-temurin-(jre|jdk)$/\1/')
kind=${tree##*-}
# Manual pages mean nothing in a sandbox
rm -rf "$tree/man"

# It must start; its CA store (a link to the system's /etc/pki/java/cacerts) is the Platform's job
"$tree/bin/java" -version 2>&1 | head -1
[ "$kind" = jre ] || "$tree/bin/javac" -version
# Links that point at an installed path must not (cacerts is the one expected exception)
bad=$(find "$tree" -type l -lname '/*' ! -name cacerts)
[ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }

finish_extension "$tree" "com.oculusdesktop.Platform.${kind^}$n" "$out"
