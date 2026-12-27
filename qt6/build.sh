#!/bin/bash
# Build com.oculusdesktop.Platform.Qt6 (Fedora's Qt 6 to run apps) and com.oculusdesktop.Sdk.Extension.qt6 (the same plus
# headers, CMake files and tools, to build them), both from one resolution so they always match.
#
# Fedora builds Qt for /usr. Both extensions keep that layout under one root, and it works from there with:
#   to run    mount at /app/extensions/qt6 with add-ld-path: lib64, and set QT_PLUGIN_PATH=/app/extensions/qt6/lib64/qt6/plugins
#             and QML2_IMPORT_PATH=/app/extensions/qt6/lib64/qt6/qml
#   to build  list it under sdk-extensions (mounted at /usr/lib/sdk/qt6), and set CMAKE_PREFIX_PATH=/usr/lib/sdk/qt6 and
#             LD_LIBRARY_PATH=/usr/lib/sdk/qt6/lib64 (for moc, rcc and uic)
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm and python3:
#   build.sh <lock-dir> <out-dir.oci>       writes <out-dir.oci> and, beside it, <out-dir without .oci>-sdk.oci
# <lock-dir> is from: scripts/resolve-extension.sh qt6 <lock-dir>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ext_root=$(cd "$here/.." && pwd)
. "$ext_root/config.env"
. "$ext_root/scripts/extension-lib.sh"
. "$ext_root/runtime/qt-branch.env"
lockdir=${1:?usage: build.sh <lock-dir> <out-dir.oci>}
out=${2:?usage: build.sh <lock-dir> <out-dir.oci>}
branch=$OS_VERSION-$QT_BRANCH

python3 -I -c 'import json, sys
evr = next(r["evr"] for r in json.load(open(sys.argv[1])) if r["name"] == "qt6-qtbase")
minor = ".".join(evr.split(":")[-1].split(".")[:2])
if minor != sys.argv[2]:
    sys.exit(f"Fedora has Qt {minor}, not {sys.argv[2]}: set QT_BRANCH in runtime/qt-branch.env and move the apps to it")' \
    "$lockdir/lock.json" "$QT_BRANCH"

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT

# pack <tree> <root64> <directory of /usr to keep>...
pack() {
    local tree=$1 r=$2 dir
    shift 2
    mkdir -p "$tree/share/licenses"
    for dir in "$@"; do
        if [ -d "$r/usr/$dir" ]; then mkdir -p "$tree/$(dirname "$dir")"; cp -a "$r/usr/$dir" "$tree/$dir"; fi
    done
    rm -rf "$tree/lib64/.build-id" "$tree/lib64/debug"
    for dir in "$r"/usr/share/licenses/*; do
        if [ -d "$dir" ]; then cp -a "$dir" "$tree/share/licenses/"; fi
    done
}

check_links() {
    local bad dead
    bad=$(find "$1" -type l -lname '/*')
    [ -z "$bad" ] || { echo "absolute links:" >&2; echo "$bad" >&2; exit 1; }
    dead=$(find "$1" -xtype l)
    [ -z "$dead" ] || { echo "dead links:" >&2; echo "$dead" >&2; exit 1; }
}

mkdir "$work/run" "$work/dev"
unpack_locks "$work/run" "$lockdir/lock.json"
pack "$work/run/tree" "$work/run/root64" lib64 share/qt6
relocate_links "$work/run/tree" /usr/lib64 "$work/run/tree/lib64"
ldconfig -n "$work/run/tree/lib64"

unpack_locks "$work/dev" "$lockdir/lock.json" "$lockdir/lock-devel.json"
pack "$work/dev/tree" "$work/dev/root64" bin include lib64 share/qt6
relocate_links "$work/dev/tree" /usr/lib64 "$work/dev/tree/lib64"
ldconfig -n "$work/dev/tree/lib64"

check_links "$work/run/tree"
check_links "$work/dev/tree"

EXT_TREE_OUT=${EXT_TREE_OUT:-} finish_extension "$work/run/tree" com.oculusdesktop.Platform.Qt6 "$out" "$branch"
EXT_TREE_OUT=${EXT_TREE_OUT:+$EXT_TREE_OUT-sdk} finish_extension "$work/dev/tree" com.oculusdesktop.Sdk.Extension.qt6 "${out%.oci}-sdk.oci" "$branch"
