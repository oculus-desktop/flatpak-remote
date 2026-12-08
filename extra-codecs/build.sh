#!/bin/bash
# Build the Extra Codecs extension and its stub app (the patent-encumbered RPM Fusion codecs, opt-in).
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, python3-gobject, librsvg2-tools, rpm, curl, python3-pyyaml:
#   build.sh <out-dir>
# Writes <out-dir>/ext.oci, <out-dir>/app.oci, <out-dir>/ext-i386.oci, <out-dir>/openh264-i386.oci and <out-dir>/fingerprint (a hash of the exact RPMs and build inputs,
# so the workflow publishes only when something changed).
#
# No codec is stored in the image. The extension is Flatpak extra data: the user's machine downloads the RPMs from RPM
# Fusion's servers (URLs and sha256 recorded here) and unpacks them (apply_extra). We still download them here to
# record their checksums and to verify RPM Fusion's signature, so a tampered or replaced package fails the build.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
. "$root/config.env"
out=${1:?usage: build.sh <out-dir>}
mkdir -p "$out"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

dnf -y install "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$FEDORA_RELEASE.noarch.rpm" >/dev/null
repos=(--releasever="$FEDORA_RELEASE" --disablerepo='*' --enablerepo=fedora --enablerepo=updates \
       --enablerepo=rpmfusion-free --enablerepo=rpmfusion-free-updates)

# The runtime's own package lists: what is (or is about to be) in the Platform
runtime_files="$root/state/platform-versions.txt,$root/runtime/oculus-platform-fedora-packages.txt"
python3 "$here/resolve.py" "$here/packages.txt" "$runtime_files" "${repos[@]}" > "$work/resolved.json"
# The 32-bit half resolves against what the i386 extension holds
python3 "$root/scripts/resolve-rpm-bundle.py" resolve "$root/compat-i386/packages.txt" --arch i686 -- "${repos[0]}" \
    | python3 -c 'import json, sys; print("\n".join(r["name"] for r in json.load(sys.stdin)))' > "$work/compat-names.txt"
python3 "$here/resolve.py" "$here/packages-i386.txt" "$work/compat-names.txt" --arch=i686 "${repos[@]}" > "$work/resolved-i386.json"

# The key came with rpmfusion-free-release
rpm --import /usr/share/pki/rpm-gpg/RPM-GPG-KEY-rpmfusion-free-fedora-"$FEDORA_RELEASE"

# lock <resolved.json> <rpms.json>: download from RPM Fusion's canonical URLs (what the user's Flatpak fetches; mirrors
# differ, this host is stable), verify RPM Fusion's signature, record sha256 and size
lock() {
    local resolved=$1 locked=$2 dir name version url f
    dir=$(mktemp -d -p "$work")
    python3 - "$resolved" "$FEDORA_RELEASE" > "$dir/urls.tsv" <<'PY'
import json, os, sys
rel = sys.argv[2]
base = {
    "rpmfusion-free": f"https://download1.rpmfusion.org/free/fedora/releases/{rel}/Everything/x86_64/os/",
    "rpmfusion-free-updates": f"https://download1.rpmfusion.org/free/fedora/updates/{rel}/x86_64/",
}
for p in json.load(open(sys.argv[1])):
    if p["repoid"] not in base:
        sys.exit(f"no canonical URL for repo {p['repoid']}")
    loc = p["location"]
    if "://" in loc:
        # dnf reports the mirror it picked as an absolute URL: keep the path below /free/fedora/ and use the canonical host
        if "/free/fedora/" not in loc:
            sys.exit(f"unexpected package location {loc}")
        url = "https://download1.rpmfusion.org/free/fedora/" + loc.split("/free/fedora/", 1)[1]
    else:
        url = base[p["repoid"]] + loc.lstrip("/")    # relative to the repo ("Packages/x/foo.rpm")
    print(p["name"], p["version"], url, sep="\t")
PY
    : > "$dir/rpms.tsv"
    while IFS=$'\t' read -r name version url; do
        f="$dir/$name.rpm"
        curl -fsSL --retry 3 "$url" -o "$f"
        rpm -K "$f" | grep -q 'digests signatures OK' || { echo "bad signature: $name ($url)" >&2; exit 1; }
        printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$version" "$url" "$(sha256sum "$f" | cut -d' ' -f1)" "$(stat -c %s "$f")" >> "$dir/rpms.tsv"
    done < "$dir/urls.tsv"
    python3 - "$dir/rpms.tsv" > "$locked" <<'PY'
import json, sys
rows = [l.rstrip("\n").split("\t") for l in open(sys.argv[1]) if l.strip()]
json.dump([dict(zip(("name", "version", "url", "sha256", "size"), r)) for r in rows], sys.stdout, indent=1)
PY
}
lock "$work/resolved.json" "$work/rpms.json"
lock "$work/resolved-i386.json" "$work/rpms-i386.json"

# Cisco's 32-bit OpenH264: check it is still the file we pinned, and learn its size
. "$here/openh264-i386.env"
curl -fsSL --retry 3 "$OPENH264_URL" -o "$work/openh264.bz2"
echo "$OPENH264_SHA256  $work/openh264.bz2" | sha256sum -c --quiet

# Icons: the extension's cached PNGs are rendered from the HIG-style SVGs, each size from its own drawing
rsvg-convert -w 64 -h 64 "$here/app/com.oculusdesktop.ExtraCodecs-64.svg" -o "$work/icon-64.png"
rsvg-convert -w 128 -h 128 "$here/app/com.oculusdesktop.ExtraCodecs.svg" -o "$work/icon-128.png"

python3 "$here/make-extra-codecs.py" "$work/rpms.json" "$out" --rpms-i386 "$work/rpms-i386.json" \
    --openh264-size "$(stat -c %s "$work/openh264.bz2")" --png-64 "$work/icon-64.png" --png-128 "$work/icon-128.png"

# Fingerprint: the exact packages and the files that shape the images (a rebuild is only worth publishing if it differs)
{ cat "$work/rpms.json" "$work/rpms-i386.json"; sha256sum "$here"/apply_extra* "$here"/openh264-i386.env \
    "$here"/make-extra-codecs.py "$here"/app/* "$root/config.env"; } \
    | sha256sum | cut -c1-16 > "$out/fingerprint"
echo "built Extra Codecs: $(grep -c '"url"' "$work/rpms.json") + $(grep -c '"url"' "$work/rpms-i386.json") (32-bit) packages, fingerprint $(cat "$out/fingerprint")" >&2
