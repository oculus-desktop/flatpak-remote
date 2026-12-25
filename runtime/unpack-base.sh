#!/bin/bash
# Unpack Fedora's runtime image into a tree dnf can work on.
#   unpack-base.sh <base-oci-dir> <work-dir>
# <work-dir>/base gets the image's layer as it is; <work-dir>/root gets a root whose /usr is the runtime's files/
# and whose /etc is usr/etc. Used by the build (make-delta.sh) and by the update check (fedora-versions.sh).
set -euo pipefail

base=${1:?usage: unpack-base.sh <base-oci-dir> <work-dir>}
work=${2:?usage: unpack-base.sh <base-oci-dir> <work-dir>}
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

cp -a "$work/base/files" "$work/root/usr"
ln -s usr/etc "$work/root/etc"
# Some packages list files under /lib (libgcc): the same directory as /usr/lib, as on a real system
ln -s usr/lib "$work/root/lib"
ln -s usr/lib64 "$work/root/lib64"
