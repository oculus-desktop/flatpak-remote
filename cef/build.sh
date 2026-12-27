#!/bin/bash
# Build com.oculusdesktop.Platform.Cef (Fedora's Chromium Embedded Framework to run apps) and
# com.oculusdesktop.Sdk.Extension.cef (headers, wrapper sources and FindCEF.cmake, to build them).
#
# Fedora installs CEF for /usr. The runtime extension holds libcef and its data flat in lib64 (CEF looks for its resources
# beside libcef.so). Apps:
#   to run    mount at /app/extensions/cef with add-ld-path: lib64. Start through zypak, which keeps Chromium's sandbox:
#               ZYPAK_CEF_LIBRARY_PATH=/app/extensions/cef/lib64/libcef.so ZYPAK_ZYGOTE_STRATEGY_SPAWN=0 zypak-wrapper <app>
#             (needs zypak with the stat64 patch, packages/specs/oculus-zypak)
#   to build  list it under sdk-extensions (mounted at /usr/lib/sdk/cef) and add
#             /usr/lib/sdk/cef/share/cmake/Modules to CMAKE_MODULE_PATH; find_package(CEF) then works
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm and python3:
#   build.sh <lock-dir> <out-dir.oci>       writes <out-dir.oci> and <out-dir without .oci>-sdk.oci
# <lock-dir> is from: scripts/resolve-extension.sh cef <lock-dir>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ext_root=$(cd "$here/.." && pwd)
. "$ext_root/config.env"
. "$ext_root/scripts/extension-lib.sh"
. "$ext_root/runtime/cef-branch.env"
lockdir=${1:?usage: build.sh <lock-dir> <out-dir.oci>}
out=${2:?usage: build.sh <lock-dir> <out-dir.oci>}
branch=$OS_VERSION-$CEF_BRANCH

python3 -I -c 'import json, sys
evr = next(r["evr"] for r in json.load(open(sys.argv[1])) if r["name"] == "cef")
major = evr.split(":")[-1].split(".")[0]
if major != sys.argv[2]:
    sys.exit(f"Fedora has CEF {major}, not {sys.argv[2]}: set CEF_BRANCH in runtime/cef-branch.env and move the apps to it")' \
    "$lockdir/lock.json" "$CEF_BRANCH"

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT
mkdir "$work/run" "$work/dev"

unpack_locks "$work/run" "$lockdir/lock.json"
r="$work/run/root64"
tree="$work/run/tree"
mkdir -p "$tree/lib64" "$tree/share/licenses"
cp -a "$r"/usr/lib64/cef/. "$tree/lib64/"
cp -a "$r"/usr/lib64/libcrc32c.so* "$tree/lib64/"
cp -a "$r"/usr/share/licenses/. "$tree/share/licenses/"

unpack_locks "$work/dev" "$lockdir/lock.json" "$lockdir/lock-devel.json"
r="$work/dev/root64"
sdk="$work/dev/tree"
mkdir -p "$sdk/lib64" "$sdk/include" "$sdk/src" "$sdk/share/cmake/Modules" "$sdk/share/licenses"
cp -a "$r"/usr/lib64/cef "$sdk/lib64/cef"
cp -a "$r"/usr/lib64/libcrc32c.so* "$sdk/lib64/cef/"
cp -a "$r"/usr/include/cef "$sdk/include/cef"
cp -a "$r"/usr/src/cef-* "$sdk/src/cef"
cp -a "$r"/usr/share/licenses/. "$sdk/share/licenses/"
# FindCEF.cmake names the installed paths
sed -e 's#/usr/include/cef#/usr/lib/sdk/cef/include/cef#' -e 's#PATHS /usr/lib64/cef#PATHS /usr/lib/sdk/cef/lib64/cef#' \
    -e 's#/usr/src/cef-[0-9.]*#/usr/lib/sdk/cef/src/cef#' "$r/usr/share/cmake/Modules/FindCEF.cmake" > "$sdk/share/cmake/Modules/FindCEF.cmake"
if grep -E '(HINTS|PATHS) /usr/(include|lib64|src)' "$sdk/share/cmake/Modules/FindCEF.cmake" >&2; then
    echo "FindCEF.cmake still names /usr: Fedora changed it" >&2
    exit 1
fi

for t in "$tree" "$sdk"; do
    bad=$(find "$t" -type l -lname '/*')
    [ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }
done

finish_extension "$tree" com.oculusdesktop.Platform.Cef "$out" "$branch"
EXT_TREE_OUT=${EXT_TREE_OUT:+$EXT_TREE_OUT-sdk} finish_extension "$sdk" com.oculusdesktop.Sdk.Extension.cef "${out%.oci}-sdk.oci" "$branch"
