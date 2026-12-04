#!/bin/bash
# Compute the Oculus delta on top of Fedora's runtime layer.
#   make-delta.sh <base-oci-dir> <packages-file> <out-delta-dir>
# Unpacks Fedora's (single) runtime layer, installs the Oculus packages over it with dnf (Fedora's rpmdb is in
# the layer, so only packages the base lacks are installed), and keeps just the files that are new or changed.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

base=${1:?usage: make-delta.sh <base-oci-dir> <packages-file> <out-delta-dir>}
packages=${2:?}
out=${3:?}
pantheon_repo=${PANTHEON_REPO:-/repo}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/base" "$work/root"

# The base image has exactly one layer (Fedora builds it that way); refuse to guess otherwise
layers=$(python3 -c "
import json,sys
d='$base'
idx=json.load(open(d+'/index.json'))
m=json.load(open(d+'/blobs/'+idx['manifests'][0]['digest'].replace(':','/')))
print('\n'.join(l['digest'] for l in m['layers']))")
[ "$(echo "$layers" | wc -l)" -eq 1 ] || { echo "expected a single base layer, got: $layers" >&2; exit 1; }
tar -xzf "$base/blobs/${layers/:/\/}" -C "$work/base"

# Install into a root whose /usr is the Fedora runtime's files/ and whose /etc is usr/etc
cp -a "$work/base/files" "$work/root/usr"
ln -s usr/etc "$work/root/etc"

repo_opts=()
if [ -d "$pantheon_repo" ]; then
    repo_opts=(--repofrompath="oculus-pantheon,file://$pantheon_repo" --setopt=oculus-pantheon.gpgcheck=0)
fi

dnf -y --installroot="$work/root" --use-host-config --releasever="$FEDORA_RELEASE" "${repo_opts[@]}" \
    --setopt=install_weak_deps=False --setopt=tsflags=nodocs \
    install $(grep -hv '^\s*#\|^\s*$' "$packages")

mkdir -p "$out/files"
rsync -a -c -m --compare-dest="$work/base/files/" \
    --exclude='/lib/sysimage/***' --exclude='/share/doc/***' --exclude='/share/man/***' --exclude='/share/info/***' \
    "$work/root/usr/" "$out/files/"
echo "delta: $(find "$out/files" -type f | wc -l) files, $(du -sh "$out" | cut -f1)"
