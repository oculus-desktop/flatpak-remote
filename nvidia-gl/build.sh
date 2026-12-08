#!/bin/bash
# Build org.fedoraproject.Platform.GL.nvidia-<version> (the NVIDIA OpenGL/EGL/Vulkan/VA libraries for Flatpak apps) from
# NVIDIA's official Fedora RPMs, as an OCI Flatpak extension image.
#
# Flatpak mounts GL extensions whose name ends in the host's active driver ("nvidia-620-70-10" for kernel module 620.70.10)
# into the sandbox, but only when its version matches the host's driver exactly. The runtime's extension point
# [Extension org.fedoraproject.Platform.GL] (versions=f<N>, subdirectories=true, download-if=active-gl-driver) then installs
# it automatically on NVIDIA machines. Fedora ships no such extension, so the Oculus remote publishes one per driver version.
#
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with dnf, cpio, rpm, binutils and python3:
#   build.sh <driver-version> <out-dir.oci> [<out-32bit-dir.oci>]
# With a third argument it also builds org.fedoraproject.Platform.GL32.nvidia-<version>, the 32-bit libraries, which
# 32-bit apps (Steam) mount beside Oculus's i386 extension. It holds libraries only: the 64-bit extension's loader
# manifests name bare sonames, so they serve 32-bit processes too, and a second copy could list the GPU twice.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../config.env"

nv=${1:?usage: build.sh <driver-version> <out-dir.oci>}
out=${2:?usage: build.sh <driver-version> <out-dir.oci>}
out32=${3:-}
ext="org.fedoraproject.Platform.GL.nvidia-${nv//./-}"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
rpms="$work/rpms"; root="$work/root"; tree="$work/tree"
mkdir -p "$rpms" "$root" "$tree"/{lib,vdpau,glvnd/egl_vendor.d,egl/egl_external_platform.d,vulkan/icd.d,vulkan/implicit_layer.d}

# NVIDIA publishes a repo per Fedora release and lags new ones: use the newest release that carries this version
# (same rule as os-image/nvidia/lib.sh, so the userspace here is the exact build the image ships)
repo=""
for n in $(seq "$FEDORA_RELEASE" -1 $((FEDORA_RELEASE - 3))); do
    url="https://developer.download.nvidia.com/compute/cuda/repos/fedora$n/x86_64"
    if dnf -q repoquery --disablerepo='*' --repofrompath="nv,$url" --setopt=nv.gpgcheck=0 --available "nvidia-driver-libs-3:$nv" 2>/dev/null | grep -q .; then
        repo=$url; rel="fedora$n"; break
    fi
done
[ -n "$repo" ] || { echo "NVIDIA driver $nv is not in NVIDIA's Fedora repos" >&2; exit 1; }
key=$(curl -fsSL "$repo/cuda-$rel.repo" | sed -n 's/^gpgkey=//p' | head -n1)
printf '[nvidia-gl]\nname=NVIDIA\nbaseurl=%s\nenabled=1\ngpgcheck=1\ngpgkey=%s\n' "$repo" "$key" > /etc/yum.repos.d/nvidia-gl.repo
echo "using $repo for $nv" >&2

# nvidia-driver-common holds libnvidia-gpucomp (which the GL and EGL cores link to) and libnvidia-ml
dnf -y download --destdir "$rpms" --arch x86_64 "nvidia-driver-libs-3:$nv" "nvidia-driver-cuda-libs-3:$nv" \
    "nvidia-driver-common-3:$nv" egl-gbm egl-wayland2 egl-x11
for f in "$rpms"/*.rpm; do rpm2cpio "$f" | (cd "$root" && cpio -idm --quiet); done

u="$root/usr"
# Libraries (including the sonames and the GBM/VDPAU plugins). Unversioned development symlinks are not needed.
find "$u/lib64" -maxdepth 1 \( -name 'libnvidia-*' -o -name 'libGLX_nvidia*' -o -name 'libEGL_nvidia*' -o -name 'libGLESv*_nvidia*' \
    -o -name 'libcuda*' -o -name 'libnvcuvid*' -o -name 'libnvoptix*' \) \( -type f -o -type l \) -exec cp -a {} "$tree/lib/" \;
find "$tree/lib" -maxdepth 1 -type l -name '*.so' -delete
[ -d "$u/lib64/gbm" ] && { mkdir -p "$tree/lib/gbm"; cp -a "$u"/lib64/gbm/* "$tree/lib/gbm/"; }
[ -d "$u/lib64/vdpau" ] && cp -a "$u"/lib64/vdpau/* "$tree/vdpau/"
# Manifests that tell the loaders where the libraries are (they use plain sonames, resolved through add-ld-path=lib)
cp -a "$u"/share/glvnd/egl_vendor.d/*.json "$tree/glvnd/egl_vendor.d/"
cp -a "$u"/share/vulkan/icd.d/nvidia_icd*.json "$tree/vulkan/icd.d/"
cp -a "$u"/share/vulkan/implicit_layer.d/nvidia_layers.json "$tree/vulkan/implicit_layer.d/" 2>/dev/null || true
cp -a "$u"/share/egl/egl_external_platform.d/*.json "$tree/egl/egl_external_platform.d/" 2>/dev/null || true

# Some manifests name the library by absolute host path (the Vulkan ICD does); inside the sandbox the library is found
# through the extension's ld path, so use the plain soname
find "$tree" -name '*.json' -exec sed -i -E 's#"library_path"([[:space:]]*):([[:space:]]*)"/[^"]*/([^"/]+)"#"library_path"\1:\2"\3"#' {} +
if grep -rn '"library_path"[^,]*"/' "$tree" --include='*.json'; then echo "a manifest still points at an absolute path" >&2; exit 1; fi

# Fail the build rather than publish an extension that silently falls back to software rendering
for need in "lib/libGLX_nvidia.so.0" "lib/libEGL_nvidia.so.0" "lib/libnvidia-glcore.so.$nv" "lib/libcuda.so.1" \
            glvnd/egl_vendor.d/10_nvidia.json vulkan/icd.d/nvidia_icd.x86_64.json egl/egl_external_platform.d/15_nvidia_gbm.json; do
    [ -e "$tree/$need" ] || [ -L "$tree/$need" ] || { echo "extension is missing $need" >&2; exit 1; }
done
grep -q 'libGLX_nvidia.so.0' "$tree/vulkan/icd.d/nvidia_icd.x86_64.json"
# Every NVIDIA library that another one links to must be in the extension (the runtime has none of them)
check_nvidia_deps() {
    local dir=$1 elf lib
    while IFS= read -r elf; do
        while IFS= read -r lib; do
            [ -e "$dir/lib/$lib" ] || { echo "${elf#"$dir"/} needs $lib, which is not in the extension" >&2; exit 1; }
        done < <(readelf -d "$elf" 2>/dev/null | sed -n 's/.*(NEEDED).*\[\(\(libnv\|libcuda\|libGLX_nvidia\|libEGL_nvidia\)[^]]*\)\].*/\1/p')
    done < <(find "$dir/lib" -type f -name '*.so*')
}
check_nvidia_deps "$tree"
# No absolute links into the host: every link must resolve inside the extension
while IFS= read -r l; do
    t=$(readlink "$l"); case "$t" in /*) echo "absolute symlink $l -> $t" >&2; exit 1 ;; esac
    [ -e "$l" ] || { echo "dangling symlink $l -> $t" >&2; exit 1; }
done < <(find "$tree" -type l)

python3 "$here/make-extension.py" "$tree" "$ext" "f$FEDORA_RELEASE" "$out"
echo "built $ext ($(du -sh "$tree" | cut -f1) installed)"

[ -n "$out32" ] || exit 0
ext32="org.fedoraproject.Platform.GL32.nvidia-${nv//./-}"
rpms32="$work/rpms32"; root32="$work/root32"; tree32="$work/tree32"
mkdir -p "$rpms32" "$root32" "$tree32"/{lib/gbm,vdpau}
dnf -y download --destdir "$rpms32" --arch i686 "nvidia-driver-libs-3:$nv" "nvidia-driver-cuda-libs-3:$nv" \
    "nvidia-driver-common-3:$nv" egl-gbm egl-wayland2 egl-x11
for f in "$rpms32"/*.rpm; do rpm2cpio "$f" | (cd "$root32" && cpio -idm --quiet); done
u32="$root32/usr"
find "$u32/lib" -maxdepth 1 \( -name 'libnvidia-*' -o -name 'libGLX_nvidia*' -o -name 'libEGL_nvidia*' -o -name 'libGLESv*_nvidia*' \
    -o -name 'libcuda*' -o -name 'libnvcuvid*' \) \( -type f -o -type l \) -exec cp -a {} "$tree32/lib/" \;
find "$tree32/lib" -maxdepth 1 -type l -name '*.so' -delete
[ -d "$u32/lib/gbm" ] && cp -a "$u32"/lib/gbm/. "$tree32/lib/gbm/"
[ -d "$u32/lib/vdpau" ] && cp -a "$u32"/lib/vdpau/. "$tree32/vdpau/"
for need in lib/libGLX_nvidia.so.0 lib/libEGL_nvidia.so.0 "lib/libnvidia-glcore.so.$nv"; do
    [ -e "$tree32/$need" ] || { echo "32-bit extension is missing $need" >&2; exit 1; }
done
check_nvidia_deps "$tree32"
python3 "$here/make-extension.py" "$tree32" "$ext32" "f$FEDORA_RELEASE" "$out32"
echo "built $ext32 ($(du -sh "$tree32" | cut -f1) installed)"
