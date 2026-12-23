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
# Some packages list files under /lib (libgcc): the same directory as /usr/lib, as on a real system
ln -s usr/lib "$work/root/lib"
ln -s usr/lib64 "$work/root/lib64"

repo_opts=()
if [ -d "$pantheon_repo" ]; then
    repo_opts=(--repofrompath="oculus-pantheon,file://$pantheon_repo" --setopt=oculus-pantheon.gpgcheck=0)
fi

# Take only the Oculus packages themselves. Letting dnf resolve dependencies would pull -devel packages and newer
# Fedora builds into the delta (Fedora's base image can lag the repos), diverging from Fedora's runtime. Scriptlets are
# skipped (they need a full system); dependencies are checked below instead.
mkdir -p "$work/rpms"
dnf -y download --use-host-config --releasever="$FEDORA_RELEASE" "${repo_opts[@]}" --destdir="$work/rpms" \
    --arch="$ARCH" --arch=noarch $(grep -hv '^\s*#\|^\s*$' "$packages")
# Fedora ships malcontent too: taking its build would silently lose subdomain blocking
if grep -qx malcontent-libs "$packages" && ! compgen -G "$work/rpms/malcontent-libs-*.oculus*.rpm" >/dev/null; then
    echo "malcontent-libs isn't the Oculus build (is it in the Pantheon repo yet?)" >&2
    exit 1
fi
# Fedora ships glib2 too: taking its build would drop XDG Intents, which our apps need
if grep -qx glib2 "$packages" && ! compgen -G "$work/rpms/glib2-[0-9]*.oculus*.rpm" >/dev/null; then
    echo "glib2 isn't the Oculus build (is it in the Pantheon repo yet?)" >&2
    exit 1
fi
# The same for gstreamer1-plugins-base: Fedora's build brings back the NVIDIA video crash
if grep -qx gstreamer1-plugins-base "$packages" && ! compgen -G "$work/rpms/gstreamer1-plugins-base-[0-9]*.oculus*.rpm" >/dev/null; then
    echo "gstreamer1-plugins-base isn't the Oculus build (is it in the Pantheon repo yet?)" >&2
    exit 1
fi
# Extra Fedora packages for this runtime kind (e.g. -devel libraries in the SDK). Resolved against the base's own rpmdb,
# so only what the runtime lacks is downloaded.
fedora_list="$here/oculus-${RUNTIME_KIND:-platform}-fedora-packages.txt"
if [ -f "$fedora_list" ] && grep -qv '^\s*#\|^\s*$' "$fedora_list"; then
    dnf -y download --resolve --use-host-config --releasever="$FEDORA_RELEASE" --installroot="$work/root" \
        --arch="$ARCH" --arch=noarch \
        --destdir="$work/rpms" $(grep -hv '^\s*#\|^\s*$\|^!' "$fedora_list")
    # "!name" lines: take just that package, without dependency resolution (its dependency is met by a differently
    # named package the base already has, e.g. lash-devel wants jack-audio-connection-kit-devel, the base has pipewire's)
    if grep -q '^!' "$fedora_list"; then
        dnf -y download --use-host-config --releasever="$FEDORA_RELEASE" --installroot="$work/root" \
            --arch="$ARCH" --arch=noarch \
            --destdir="$work/rpms" $(grep -h '^!' "$fedora_list" | tr -d '!')
    fi
fi
# 32-bit development packages (the SDK only), for apps that build i686 helpers with gcc -m32
i686_list="$here/oculus-${RUNTIME_KIND:-platform}-i686-packages.txt"
if [ -f "$i686_list" ]; then
    dnf -y download --resolve --use-host-config --releasever="$FEDORA_RELEASE" --installroot="$work/root" \
        --arch=i686 --arch=noarch --destdir="$work/rpms" $(grep -hv '^\s*#\|^\s*$' "$i686_list")
fi
# Fedora's runtime images can lag a glibc update. The downloads above then bring the newer glibc, and with it every
# language pack: gigabytes in the delta, as hardlinked locale files are copied one by one. The base's own stay.
rm -f "$work"/rpms/glibc-all-langpacks-*.rpm "$work"/rpms/glibc-langpack-*.rpm
# Packages the base already has at this exact version (listed explicitly, so dnf still downloaded them) are left alone,
# but only if the base really has their libraries: Fedora's SDK image can record a package in its rpmdb while the files
# were left out (llvm-libs), and then the package has to be taken after all
replace=()
for f in "$work"/rpms/*.rpm; do
    if rpm --root="$work/root" -q "$(rpm -qp --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}' "$f")" >/dev/null 2>&1; then
        absent=""
        while IFS= read -r lib; do
            [ -e "$work/root$lib" ] || { absent=$lib; break; }
        done < <(rpm -qpl "$f" | grep -E '^/usr/lib(64)?/[^/]+\.so\.[0-9][0-9.]*$')
        if [ -z "$absent" ]; then
            echo "already in the base: $(basename "$f")"
            rm -f "$f"
        else
            echo "in the base's rpmdb but $absent is missing, taking $(basename "$f")"
            replace+=(--replacepkgs)
        fi
    fi
done
rpm --root="$work/root" --nodeps --noscripts --nosignature "${replace[@]:0:1}" -Uvh "$work"/rpms/*.rpm

# Scriptlets were skipped, so recompile the GSettings schema cache here: packages like evolution-data-server add schemas
# that apps can't load (GLib aborts "Settings schema ... is not installed") until gschemas.compiled lists them
glib-compile-schemas "$work/root/usr/share/glib-2.0/schemas"

# 32-bit support for apps that mount Fedora's i686 userspace (com.oculusdesktop.Platform.Compat.i386) at
# /app/lib/i386-linux-gnu: those libraries have /usr/lib/<name> compiled in, so the names point there. The links dangle
# in other apps. They are relative, so they also resolve under /run/parent.
for name in $(grep -v '^\s*#\|^\s*$' "$here/i386-links.txt"); do
    if [ -e "$work/root/usr/lib/$name" ] || [ -L "$work/root/usr/lib/$name" ]; then
        # The SDK has real 32-bit files there (its i686 packages); the platform must not
        [ -f "$i686_list" ] && continue
        echo "/usr/lib/$name is already in the runtime; it can't become a link into the i386 extension" >&2
        exit 1
    fi
    ln -s "../../app/lib/i386-linux-gnu/$name" "$work/root/usr/lib/$name"
done
ln -sfn ../../app/lib/i386-linux-gnu "$work/root/usr/lib/i386-linux-gnu"

# Versions of everything in the resulting runtime (Fedora's base plus our additions): apps use them to decide whether a
# bundled library can be replaced by Fedora's
if [ -n "${VERSIONS_OUT:-}" ]; then
    rpm --root="$work/root" -qa --qf '%{NAME} %{VERSION}\n' | sort -u > "$VERSIONS_OUT"
fi

# A hash of each library in the resulting runtime: an app is rebuilt when one it links to changes
if [ -n "${LIBS_OUT:-}" ]; then
    python3 "$here/list-libs.py" "$work/root/usr" "$LIBS_OUT"
fi

mkdir -p "$out/files"
python3 "$here/tree-delta.py" "$work/base/files" "$work/root/usr" "$out/files"

# Every shared library the delta's binaries need must exist in Fedora's runtime or in the delta
missing=0
while IFS= read -r elf; do
    for lib in $(readelf -d "$elf" 2>/dev/null | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p'); do
        if ! find "$work/root/usr/lib64" "$work/root/usr/lib" -name "$lib" -print -quit 2>/dev/null | grep -q .; then
            echo "missing dependency: $elf needs $lib" >&2
            missing=1
        fi
    done
done < <(find "$out/files" -type f \( -name '*.so*' -o -perm -u+x \) -exec sh -c 'for f; do head -c4 "$f" | grep -q "ELF" && echo "$f"; done' sh {} +)
[ "$missing" -eq 0 ] || exit 1

echo "delta: $(find "$out/files" -type f | wc -l) files, $(du -sh "$out" | cut -f1)"
