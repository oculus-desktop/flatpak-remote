#!/bin/bash
# Build com.oculusdesktop.Platform or com.oculusdesktop.Sdk as an OCI Flatpak image.
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with skopeo, rsync, python3 and dnf:
#   build-runtime.sh <platform|sdk> <out-dir.oci>
#
# The image is Fedora's published runtime layer, unchanged, then a "Fedora Updates" layer (Fedora's newer builds of
# the packages in it), then the Oculus layer holding what the Oculus packages add or change. Nothing from Fedora is
# rebuilt or repackaged, so it follows Fedora's daily updates just by re-running this.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

kind=${1:?usage: build-runtime.sh <platform|sdk> <out-dir.oci>}
out=${2:?usage: build-runtime.sh <platform|sdk> <out-dir.oci>}
case "$kind" in
    platform) name=com.oculusdesktop.Platform; base=flatpak-runtime ;;
    sdk) name=com.oculusdesktop.Sdk; base=flatpak-sdk ;;
    *) echo "unknown runtime kind: $kind" >&2; exit 2 ;;
esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

skopeo copy "docker://registry.fedoraproject.org/f$FEDORA_RELEASE/$base:latest" "oci:$work/base:latest"
VERSIONS_OUT="$out.versions" LIBS_OUT="$out.libs" RUNTIME_KIND="$kind" "$here/make-delta.sh" "$work/base" "$here/oculus-$kind-packages.txt" "$work/delta" "$work/updates"

# Fail early if the Oculus pieces didn't make it in
for lib in 'libgranite-7.so.7' 'libgranite.so.6' 'libgranite-9.so.*' 'libmarble-core-1.so.*' 'libmarble-6.so.*' 'libmarble-7.so.*' 'libmarble-9.so.*' 'libpwquality.so.*' 'libwingpanel-9.so.*' 'libgtk4-layer-shell.so.*'; do
    compgen -G "$work/delta/files/lib64/$lib" >/dev/null || { echo "$lib is missing from the $kind delta" >&2; exit 1; }
done

if [ "$kind" = platform ]; then
    compgen -G "$work/delta/files/lib64/libnss_malcontent.so.2" >/dev/null || { echo "the web filter module is missing from the platform delta" >&2; exit 1; }
fi

grep -qa ai-ask "$work/delta/files/share/icons/hicolor/icon-theme.cache" \
    || { echo "Marble's icons are not in the $kind icon cache" >&2; exit 1; }

python3 "$here/build-layered.py" "$work/base" "$work/delta" "$name" "$OS_VERSION" "$out" "$work/updates"
echo "built $out"
