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
. "$here/theme.env"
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

# The desktop's theme, built against exactly this Qt: it uses Qt's private interfaces. QT_THEME_SRC, STYLESHEET_SRC
# and GRANITE_SRC name local checkouts to use instead of the pinned commits.
dnf -y install git-core cmake gcc-c++ make sassc pkgconf-pkg-config wayland-devel wayland-protocols-devel \
    qt6-qtbase-devel qt6-qtbase-private-devel qt6-qtsvg-devel qt6-qtwayland-devel >/dev/null
want=$(python3 -I -c 'import json, sys
print(next(r["evr"] for r in json.load(open(sys.argv[1])) if r["name"] == "qt6-qtbase").split(":")[-1])' "$lockdir/lock.json")
got=$(rpm -q --qf '%{version}-%{release}' qt6-qtbase-devel)
[ "$got" = "$want" ] || { echo "the theme would be built with Qt $got, but the extension holds $want" >&2; exit 1; }

# fetch <repository> <commit> <dir>
fetch() {
    git init -q "$3"
    git -C "$3" fetch -q --depth 1 "https://github.com/oculus-desktop/$1" "$2"
    git -C "$3" checkout -q FETCH_HEAD
}
theme=${QT_THEME_SRC:-}
granite=${GRANITE_SRC:-}
stylesheet=${STYLESHEET_SRC:-}
if [ -z "$theme" ]; then theme=$work/theme; fetch oculus-qt-theme "$QT_THEME_COMMIT" "$theme"; fi
if [ -z "$stylesheet" ]; then stylesheet=$work/stylesheet; fetch oculus-stylesheet "$STYLESHEET_COMMIT" "$stylesheet"; fi
if [ -z "$granite" ]; then granite=$work/granite; fetch oculus-granite "$GRANITE_COMMIT" "$granite"; fi
cmake -S "$theme" -B "$work/theme-build" -DCMAKE_BUILD_TYPE=Release -DSTYLESHEET="$stylesheet/src/gtk-4.0" \
    -DGRANITE_STYLES="$granite/lib/Styles" >/dev/null
cmake --build "$work/theme-build" --parallel --target oculus-style oculus-platformtheme oculus-decoration
for tree in "$work/run/tree" "$work/dev/tree"; do
    for kind in styles platformthemes wayland-decoration-client; do
        mkdir -p "$tree/lib64/qt6/plugins/$kind"
        cp "$work/theme-build/plugins/$kind"/*.so "$tree/lib64/qt6/plugins/$kind/"
        strip "$tree/lib64/qt6/plugins/$kind"/liboculus-*.so
    done
done

check_links "$work/run/tree"
check_links "$work/dev/tree"

EXT_TREE_OUT=${EXT_TREE_OUT:-} finish_extension "$work/run/tree" com.oculusdesktop.Platform.Qt6 "$out" "$branch"
EXT_TREE_OUT=${EXT_TREE_OUT:+$EXT_TREE_OUT-sdk} finish_extension "$work/dev/tree" com.oculusdesktop.Sdk.Extension.qt6 "${out%.oci}-sdk.oci" "$branch"
