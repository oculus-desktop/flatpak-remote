#!/bin/bash
# Build com.oculusdesktop.Gaming.Umu: umu-launcher's release zipapp, which Lutris and openbnet share. An app mounts it at
# /app/share/umu, so umu-run is /app/share/umu/umu-run (where Lutris looks). It runs on the Platform's python3 and keeps what
# it downloads (the Steam Linux Runtime) in the app's own data.
#
#   build.sh <lock-dir> <out-dir.oci>
# <lock-dir> is from: scripts/resolve-extension.sh umu <lock-dir>. Needs curl, tar and python3.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ext_root=$(cd "$here/.." && pwd)
. "$ext_root/config.env"
. "$ext_root/scripts/extension-lib.sh"
lockdir=${1:?usage: build.sh <lock-dir> <out-dir.oci>}
out=${2:?usage: build.sh <lock-dir> <out-dir.oci>}

work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT
read -r url sha256 < <(python3 -I -c 'import json, sys
lock = json.load(open(sys.argv[1])); print(lock["url"], lock["sha256"])' "$lockdir/lock.json")
curl -fsSL -o "$work/umu.tar" "$url"
echo "$sha256  $work/umu.tar" | sha256sum -c --quiet
mkdir "$work/unpack" "$work/tree"
tar --no-same-owner -xf "$work/umu.tar" -C "$work/unpack"
install -m755 "$work/unpack/umu/umu-run" "$work/tree/umu-run"

finish_extension "$work/tree" com.oculusdesktop.Gaming.Umu "$out"
