#!/bin/bash
# Turn flatpak-builder's repo into an OCI bundle, skipping paid apps that are not open source.
#   package-app.sh <repo dir> <app-id> <out.oci> [<flatpak-builder state dir>]
# An app that asks for payment (x-appcenter-stripe / x-appcenter-suggested-price) is still shipped when its metainfo
# declares an open-source project_license: Oculus gives it away free and links to the developer's donation page.
# Exit 3 = the app is paid and not verifiably open source, so it was skipped.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"
repo=$1 id=$2 out=$3 state=${4:-}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
ostree --repo="$repo" checkout --subpath=/files/share "app/$id/$ARCH/stable" "$tmp/share" 2>/dev/null || true
if grep -rqsE 'x-appcenter-stripe|x-appcenter-suggested-price' "$tmp/share/metainfo" "$tmp/share/appdata" 2>/dev/null; then
    license=$({ cat "$tmp"/share/metainfo/*.xml "$tmp"/share/appdata/*.xml 2>/dev/null || true; } \
        | { grep -oE '<project_license>[^<]*</project_license>' || true; } | head -1 | sed -E 's#</?project_license>##g')
    # Open source = a declared SPDX license that is not proprietary or an unlisted LicenseRef
    if [ -z "$license" ] || echo "$license" | grep -qiE 'proprietary|licenseref|commercial'; then
        echo "$id is a paid app without an open-source license (project_license='$license'), skipping" >&2
        exit 3
    fi
    echo "$id asks for payment but is open source ($license), shipping it free"
fi

ostree --repo="$repo" checkout --user-mode "app/$id/$ARCH/stable" "$tmp/app"

# An app's own checks on what was built
if [ -x "$here/../apps/checks/$id.sh" ]; then
    "$here/../apps/checks/$id.sh" "$tmp/app"
fi

# Which platform libraries and SDK dependencies it uses, so that only a change to one of those rebuilds it
python3 "$here/app-deps.py" "$tmp/app/files" "$(dirname "$out")/deps-$id" ${state:+"$state"} \
    || { echo "::warning::can't tell which libraries $id uses; any runtime change will rebuild it"; rm -f "$(dirname "$out")/deps-$id"; }

# Function names into the binaries, and the debug symbols set aside for publishing (next to the image, as debug-<id>.tar).
# An app with none of its own binaries (Fedora RPMs, which Fedora's debuginfod covers) has no Debug ref worth keeping.
if ostree --repo="$repo" rev-parse "runtime/$id.Debug/$ARCH/stable" >/dev/null 2>&1; then
    ostree --repo="$repo" checkout --user-mode "runtime/$id.Debug/$ARCH/stable" "$tmp/debug"
    status=0
    "$here/add-minidebuginfo.sh" "$tmp/app" "$tmp/debug" "$(dirname "$out")/debug-$id.tar" || status=$?
    if [ "$status" = 0 ]; then
        # The image is made from the changed files
        flatpak build-export --arch="$ARCH" "$repo" "$tmp/app" stable
    elif [ "$status" != 3 ]; then
        exit "$status"
    fi
fi

# Services installed on the host: only declared apps may ship them, and they reach only their own
python3 "$here/sign-service.py" check "$id" "$tmp/app"
# Such an app is exported and signed by the publishing job (sign-service.py sign): a build job holds no key
if python3 -c 'import sys, yaml; sys.exit(not any(a["id"] == sys.argv[2] and a.get("host_service") for a in yaml.safe_load(open(sys.argv[1]))["apps"]))' \
    "$here/../apps/apps.yml" "$id"; then
    tar -C "$tmp/app" -cf "${out%.oci}.tar" .
    echo "built ${out%.oci}.tar, to be signed"
    exit 0
fi

flatpak build-bundle --oci --arch="$ARCH" "$repo" "$out" "$id" stable
python3 "$here/mark-oci.py" "$id" "$out"
echo "built $out"
