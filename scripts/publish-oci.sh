#!/bin/bash
# Push an OCI bundle to the registry.
#   publish-oci.sh <bundle.oci dir> <image-name>      e.g. com.oculusdesktop.calculator
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

: "${GHCR_TOKEN:?set GHCR_TOKEN}"
skopeo copy --dest-creds "${GHCR_USER:-oculus-desktop}:$GHCR_TOKEN" \
    "oci:$1" "docker://$REGISTRY_HOST/$REGISTRY_NS/$(echo "$2" | tr '[:upper:]' '[:lower:]'):latest"
