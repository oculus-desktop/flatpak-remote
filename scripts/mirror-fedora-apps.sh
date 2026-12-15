#!/bin/bash
# Build the Oculus images of the Fedora apps in apps/fedora-apps.txt into <outdir>/<app id>.oci and write
# <outdir>/fingerprint (what they were built from: Fedora's image digests, the runtime version and the retarget script).
#   mirror-fedora-apps.sh <outdir>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"
out=${1:?usage: mirror-fedora-apps.sh <outdir>}
mkdir -p "$out"
fp=$(sha256sum "$here/retarget-app.py" | cut -d' ' -f1)
while read -r repo id; do
    case "$repo" in ''|\#*) continue ;; esac
    work=$(mktemp -d)
    # Only the architecture we build for, as in mirror-fedora.sh
    skopeo copy --retry-times 3 --override-arch amd64 --override-os linux "docker://registry.fedoraproject.org/$repo:latest" "oci:$work/src:latest"
    digest=$(skopeo inspect --override-arch amd64 --override-os linux --format '{{.Digest}}' "docker://registry.fedoraproject.org/$repo:latest")
    python3 "$here/retarget-app.py" "$work/src" "$out/$id.oci" "$OS_VERSION" >/dev/null
    fp="$fp $id=$digest"
    rm -rf "$work"
done < "$here/../apps/fedora-apps.txt"
echo "$fp $OS_VERSION" | sha256sum | cut -d' ' -f1 > "$out/fingerprint"
