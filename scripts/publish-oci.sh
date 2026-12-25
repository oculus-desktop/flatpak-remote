#!/bin/bash
# Push an OCI bundle to the registry and sign what was pushed.
#   publish-oci.sh <bundle.oci dir> <image-name>      e.g. com.oculusdesktop.calculator
# Signing needs OCULUS_SIGNING_KEY. Without it the image is pushed unsigned, unless signing/enforce says clients
# already require signatures.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

: "${GHCR_TOKEN:?set GHCR_TOKEN}"
if [ -z "${OCULUS_SIGNING_KEY:-}" ] && [ -e "$here/../signing/enforce" ]; then
    echo "clients require signatures but OCULUS_SIGNING_KEY is not set: not publishing $2" >&2
    exit 1
fi
name=$(echo "$2" | tr '[:upper:]' '[:lower:]')
digest=$(mktemp)
trap 'rm -f "$digest"' EXIT
# Without the key in skopeo's environment: it has no use for it
env -u OCULUS_SIGNING_KEY skopeo copy --digestfile "$digest" --dest-creds "${GHCR_USER:-oculus-desktop}:$GHCR_TOKEN" \
    "oci:$1" "docker://$REGISTRY_HOST/$REGISTRY_NS/$name:latest"
# For the caller that needs to name what was pushed (publish-deltas.py)
[ -z "${DIGEST_OUT:-}" ] || cp "$digest" "$DIGEST_OUT"
if [ -n "${OCULUS_SIGNING_KEY:-}" ]; then
    python3 "$here/sign-image.py" "$name" "$(cat "$digest")"
fi
